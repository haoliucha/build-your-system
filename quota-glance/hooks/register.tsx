import { atom, read, update } from 'claude-code'
import type { Register, EngineInterface } from 'claude-code'

import type { Ctx, Limit } from '../types'


const limitsAtom = atom({ plugin: 'quota-glance', key: 'limits' } as const, [] as Limit[])
const nowAtom = atom({ plugin: 'quota-glance', key: 'now' } as const, 0)
const nextAtAtom = atom({ plugin: 'quota-glance', key: 'nextAt' } as const, 0)
const busyAtom = atom({ plugin: 'quota-glance', key: 'isBusy' } as const, false)
const ctxAtom = atom({ plugin: 'quota-glance', key: 'ctx' } as const, null as Ctx | null)

/** 自动拉取周期 */
const INTERVAL = 5 * 60_000
/** 用量接口：/usage 命令背后用的同一个；不消耗额度 */
const USAGE_URL = 'https://api.anthropic.com/api/oauth/usage'

const ROWS = [
  { kind: 'five_hour', label: '5h' },
  { kind: 'seven_day', label: '周' },
] as const

// 列宽（单元格）：每列包在定宽 Box 里，中文字形宽度不一也不会错位
const COL_LABEL = 3
const COL_PCT = 4
const COL_TIME = 11 // 2 格间距 + "2天15小时"
const COL_REFRESH = 5 // "↻ 4m"
const WIDE = COL_LABEL + COL_PCT + COL_TIME + COL_REFRESH
/** 浮动一行的宽度："5h 94% 1:03 · 周 51% 2天15小时 · ctx 42% · ↻ 3m" 加边框内距 */
const FLOAT = 52

/** 标准三色（Tailwind 600 档：浅色、深色背景下文字都清楚） */
const GREEN = '#16A34A'
const AMBER = '#D97706'
const RED = '#DC2626'

/**
 * 最近一次绘制选的模式：
 * - wide   输入框右侧两行组件
 * - float  右侧放不下，一行浮在输入框右上角（可点、带颜色、无前缀）
 * - status 连浮动位置都没有（终端非全屏等），退回状态栏文字
 */
type Mode = 'wide' | 'float' | 'status'
let mode: Mode = 'status'

function color(pct: number): string {
  return pct >= 90 ? RED : pct >= 70 ? AMBER : GREEN
}

function dot(pct: number): string {
  return pct >= 90 ? '🔴' : pct >= 70 ? '🟡' : '🟢'
}

/** 5h 精确到分（时钟式 "1:43"），周精确到小时（"2天15小时"） */
function until(kind: string, iso: string | undefined, now: number): string {
  if (!iso || !now) return ''
  const ms = Date.parse(iso) - now
  if (!(ms > 0)) return ''
  const m = Math.floor(ms / 60000)
  if (kind === 'five_hour') return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`
  const d = Math.floor(m / 1440)
  const h = Math.floor((m % 1440) / 60)
  return d > 0 ? `${d}天${h}小时` : `${h}小时`
}

/** context 已用百分比；还没有读数时为 null */
function ctxPct(c: Ctx | null): number | null {
  if (!c) return null
  if (typeof c.percent === 'number') return Math.round(c.percent)
  if (typeof c.tokens === 'number' && c.window > 0) return Math.round((c.tokens / c.window) * 100)
  return null
}

/** 84000 → "84k"，1000000 → "1M" */
function kTokens(n: number): string {
  if (n >= 1_000_000) return `${Number((n / 1_000_000).toFixed(1))}M`
  return `${Math.round(n / 1000)}k`
}

/** "84k/200k"；还没有回复过时只有窗口大小，返回空 */
function ctxDetail(c: Ctx | null): string {
  if (!c || typeof c.tokens !== 'number' || !(c.window > 0)) return ''
  return `${kTokens(c.tokens)}/${kTokens(c.window)}`
}

/** 距离下次自动刷新："↻ 4m"；拉取中 "↻ …" */
function refreshLabel(nextAt: number, now: number, isBusy: boolean): string {
  if (isBusy) return '↻ …'
  if (!nextAt || !now) return '↻'
  const m = Math.max(0, Math.ceil((nextAt - now) / 60000))
  return `↻ ${m}m`
}

function oneLine(limits: Limit[], ctx: Ctx | null, now: number, nextAt: number, isBusy: boolean): string {
  const parts = ROWS.map(({ kind, label }) => {
    const l = limits.find(x => x.kind === kind)
    if (!l) return `⚪ ${label} —`
    const pct = Math.round(l.percentUsed)
    const left = until(kind, l.resetsAt, now)
    return `${dot(pct)} ${label} ${pct}%${left ? ` ${left}` : ''}`
  })
  const p = ctxPct(ctx)
  parts.push(p === null ? '⚪ ctx —' : `${dot(p)} ctx ${p}%`)
  return [...parts, refreshLabel(nextAt, now, isBusy).replace(' ', '')].join('  ·  ')
}

/** 窄窗口 / 无右侧位置时，把一行写进状态栏；宽窗口时清掉 */
async function paintStatus($: EngineInterface) {
  if (mode !== 'status') {
    $.ui.status(undefined)
    return
  }
  const limits = await read($, limitsAtom)
  const now = await read($, nowAtom)
  const nextAt = await read($, nextAtAtom)
  const isBusy = await read($, busyAtom)
  const ctx = await read($, ctxAtom)
  $.ui.status(oneLine(limits, ctx, now, nextAt, isBusy))
}

/**
 * 读本会话 context，口径与官方 App 的 Context 面板一致：分母是自动压缩窗口
 * （Auto-compact at，可设置，如 400K），不是模型窗口（context.window，如 1M）。
 * "summary" 只在本地估算，不发请求。
 */
async function refreshCtx($: EngineInterface) {
  const { context } = await $.session.usage({ breakdown: 'summary' })
  const b = context.breakdown
  const ctx: Ctx = b && b.rawMaxTokens > 0
    ? { tokens: b.totalTokens, window: b.rawMaxTokens, percent: Math.min(100, (b.totalTokens / b.rawMaxTokens) * 100) }
    : { tokens: context.tokens, window: context.window, percent: context.percent }
  await update($, ctxAtom, () => ctx)
}

async function setFresh($: EngineInterface, limits: Limit[]) {
  const now = await $.clock.now()
  await update($, limitsAtom, () => limits)
  await update($, nowAtom, () => now)
  await update($, nextAtAtom, () => now + INTERVAL)
}

/** 主动拉取：用会话自己的登录凭证（只拿到句柄，看不到明文）查用量接口 */
async function pull($: EngineInterface) {
  if (await read($, busyAtom)) return
  await update($, busyAtom, () => true)
  await paintStatus($)
  try {
    // 顺带读一次本会话 context（本地数据，不发请求）；读不到也不影响拉额度
    await refreshCtx($).catch(() => {})
    const auth = await $.session.authorize()
    if (auth) {
      const res = await $.http.fetch(USAGE_URL, {
        headers: { 'anthropic-beta': 'oauth-2025-04-20', accept: 'application/json' },
        auth: auth.handle,
      })
      if (res.ok) {
        const body = JSON.parse(res.text) as Record<string, unknown>
        const limits: Limit[] = []
        for (const { kind } of ROWS) {
          const w = body[kind] as { utilization?: unknown; resets_at?: unknown } | null | undefined
          if (w && typeof w.utilization === 'number') {
            limits.push({
              kind,
              percentUsed: w.utilization,
              resetsAt: typeof w.resets_at === 'string' ? w.resets_at : undefined,
            })
          }
        }
        if (limits.length) await setFresh($, limits)
      }
    }
  } catch {
    // 接口不可用时保持被动更新：每轮对话结束引擎仍会推送最新读数
  } finally {
    const now = await $.clock.now()
    const nextAt = await read($, nextAtAtom)
    if (nextAt <= now) await update($, nextAtAtom, () => now + INTERVAL)
    await update($, busyAtom, () => false)
    await paintStatus($)
  }
}

/** 每分钟：推进时钟；到点就自动拉取 */
async function tick($: EngineInterface) {
  const now = await $.clock.now()
  await update($, nowAtom, () => now)
  if (now >= (await read($, nextAtAtom))) await pull($)
  else await paintStatus($)
}

export const register: Register = on => {
  let timer: { cancel: () => void } | undefined

  on('session.start', async ($, e, next) => {
    const r = await next(e)
    await $.command.register({
      name: 'usage-refresh',
      description: '立即刷新 5 小时 / 每周额度用量',
    })
    try {
      const usage = await $.session.usage()
      const limits = usage.rateLimits ?? []
      if (limits.length) await setFresh($, limits)
    } catch {}
    void pull($)
    timer?.cancel()
    timer = $.clock.every(60_000, () => tick($))
    return r
  })

  // 被动更新：每轮结束或某个窗口变动满 1 个百分点时，引擎推送
  on('session.measure', async ($, e, next) => {
    let isDirty = false
    if (e.changed.includes('rateLimits') && e.rateLimits.length) {
      await setFresh($, e.rateLimits)
      isDirty = true
    }
    // context 只随本会话的对话变化，跟 5 分钟轮询无关；事件里不带压缩窗口，要另读一次
    if (e.changed.includes('context')) {
      await refreshCtx($).catch(() => {})
      isDirty = true
    }
    if (isDirty) await paintStatus($)
    return next(e)
  })

  on('command.run', { command: 'usage-refresh' }, async $ => {
    await pull($)
    const limits = await read($, limitsAtom)
    const now = await read($, nowAtom)
    const ctx = await read($, ctxAtom)
    return { text: limits.length ? `已刷新：${oneLine(limits, ctx, now, now + INTERVAL, false)}` : '暂时拿不到额度数据（API key 登录时没有订阅额度）。' }
  })

  // 点击 ↻ 图标
  on('ui.message', async ($, e, next) => {
    const data = e.data as { type?: unknown } | null
    if (e.module.endsWith('refresh.tsx') && data?.type === 'refresh') void pull($)
    return next(e)
  })

  // 输入框右侧：放得下就两行三列；放不下就浮在输入框右上角一行；都不行才交给状态栏
  on('ui.render', { component: 'BesidePrompt' }, async ($, e, next) => {
    const want: Mode =
      e.props.maxColumns >= WIDE
        ? 'wide'
        : e.props.floatColumns >= FLOAT && e.props.floatRows >= 1
          ? 'float'
          : 'status'
    if (want !== mode) {
      mode = want
      await paintStatus($)
    }
    if (mode === 'status') return next(e)

    const limits = await read($, limitsAtom)
    const now = await read($, nowAtom)
    const nextAt = await read($, nextAtAtom)
    const isBusy = await read($, busyAtom)
    const ctx = await read($, ctxAtom)
    const els = $.ui.resolve(e)
    const { Box, Text } = els
    // Client 只在 terminal / desktop 上有；BesidePrompt 也只在这两处出现
    const Client = 'Client' in els ? els.Client : undefined
    const refresh = Client ? (
      <Client key="refresh" module="./refresh.tsx" props={{ label: refreshLabel(nextAt, now, isBusy), isBusy }} />
    ) : (
      <Text dimColor>{refreshLabel(nextAt, now, isBusy)}</Text>
    )

    const rows: { kind: string; label: string; pct: number | null; left: string }[] = ROWS.map(({ kind, label }) => {
      const l = limits.find(x => x.kind === kind)
      const pct = l ? Math.round(l.percentUsed) : null
      return { kind, label, pct, left: l ? until(kind, l.resetsAt, now) : '' }
    })
    // 第三行：本会话 context；浮动一行里只放百分比，宽窗口再加 "84k/200k"
    rows.push({ kind: 'ctx', label: 'ctx', pct: ctxPct(ctx), left: mode === 'wide' ? ctxDetail(ctx) : '' })
    const pctText = (pct: number | null) =>
      pct === null ? <Text dimColor>—</Text> : <Text bold color={color(pct)}>{`${pct}%`}</Text>

    if (mode === 'float') {
      // 宽 0 的格子不占输入框旁的位置；一行浮在输入框上沿右侧，带细边框遮住背后的对话
      return (
        <Box width={0}>
          <Box position="absolute" anchor="above" right={0} borderStyle="round" borderDimColor paddingX={1} flexDirection="row" gap={1}>
            {rows.map((r, i) => (
              <Box key={r.kind} flexDirection="row" gap={1}>
                {i > 0 ? <Text dimColor>·</Text> : null}
                <Text dimColor>{r.label}</Text>
                {pctText(r.pct)}
                {r.left ? <Text dimColor>{r.left}</Text> : null}
              </Box>
            ))}
            <Text dimColor>·</Text>
            {refresh}
          </Box>
        </Box>
      )
    }

    return (
      <Box flexDirection="column">
        {rows.map((r, i) => (
          <Box key={r.kind} flexDirection="row">
            <Box width={COL_LABEL}>
              <Text dimColor>{r.label}</Text>
            </Box>
            <Box width={COL_PCT} justifyContent="flex-end">
              {pctText(r.pct)}
            </Box>
            <Box width={COL_TIME} paddingLeft={2}>
              <Text dimColor>{r.left}</Text>
            </Box>
            <Box width={COL_REFRESH}>{i === 0 ? refresh : null}</Box>
          </Box>
        ))}
      </Box>
    )
  })
}

import { expect, test } from 'claude-code/testing'

const SITE = (maxColumns: number, floatColumns = 0, floatRows = 0) =>
  ({
    plugin: 'quota-glance',
    surface: 'desktop',
    component: 'BesidePrompt',
    props: { maxColumns, floatRows, floatColumns, isWorking: false, view: {} },
  }) as const

// 固定时钟，倒计时才可断言
const NOW = Date.parse('2026-12-04T10:00:00Z')
const USAGE = {
  five_hour: { utilization: 68, resets_at: new Date(NOW + 103 * 60_000 + 30_000).toISOString() },
  seven_day: { utilization: 92, resets_at: new Date(NOW + (2 * 24 + 15) * 3_600_000 + 30 * 60_000).toISOString() },
}

function mockUsage(on: any, calls: string[] = [], lines: (string | undefined)[] = []) {
  on('ui.status', (_: unknown, e: any) => {
    lines.push(e.text)
    return { value: undefined }
  })
  // 测试里没有引擎：$ 上的调用由这些替身回答，形如 { value }
  on('clock.now', () => ({ value: NOW }))
  on('session.usage', () => ({
    value: { startedAt: NOW, context: { tokens: 84_000, window: 200_000, percent: 42 }, rateLimits: [] },
  }))
  on('session.authorize', () => ({ value: { handle: 'h', kind: 'bearer' } }))
  on('http.fetch', (_: unknown, e: any) => {
    calls.push(e.url)
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(USAGE) } }
  })
  return calls
}

test('宽窗口：三行对齐，颜色按阈值，带可点的刷新图标', async ($, on) => {
  const calls = mockUsage(on)
  const ui = await $.ui.mount(SITE(40) as any)

  // 还没有数据：三行都是 —
  expect((await ui.findAll({ type: 'Text', text: '—' })).length).toBe(3)

  // 点击 ↻ → 主动拉取
  await (ui as any).post({ type: 'refresh' }, { in: 'refresh' })
  expect(calls).toEqual(['https://api.anthropic.com/api/oauth/usage'])

  const drawn = JSON.stringify(await ui.drawn())
  expect(drawn).toContain('"68%"')
  expect(drawn).toContain('#16A34A') // 68% 绿
  expect(drawn).toContain('"92%"')
  expect(drawn).toContain('#DC2626') // 92% 红
  expect(drawn).toContain('"1:43"')
  expect(drawn).toContain('2天15小时')
  expect(drawn).toContain('hooks/refresh.tsx')
  expect(drawn).toContain('↻ 5m')
  // 第三行：本会话 context
  expect(drawn).toContain('"ctx"')
  expect(drawn).toContain('"42%"')
  expect(drawn).toContain('84k/200k')
  await ui.unmount()
})

test('没有浮动位置：退回状态栏一行（带彩色圆点）', async ($, on) => {
  const lines: (string | undefined)[] = []
  mockUsage(on, [], lines)

  const ui = await $.ui.mount(SITE(12) as any)
  await $.command.run({ command: 'usage-refresh', args: '' } as any)

  const last = lines.filter(Boolean).at(-1) ?? ''
  expect(last).toContain('🟢 5h 68% 1:43')
  expect(last).toContain('🔴 周 92% 2天15小时')
  expect(last).toContain('🟢 ctx 42%')
  expect(last).toContain('↻')
  await ui.unmount()
})

test('窄窗口：一行浮在输入框右上角，可点刷新，不写状态栏', async ($, on) => {
  const calls: string[] = []
  const lines: (string | undefined)[] = []
  mockUsage(on, calls, lines)

  const ui = await $.ui.mount(SITE(12, 120, 20) as any)
  await (ui as any).post({ type: 'refresh' }, { in: 'refresh' })
  expect(calls.length).toBe(1)

  const drawn = JSON.stringify(await ui.drawn())
  expect(drawn).toContain('"position":"absolute"')
  expect(drawn).toContain('"anchor":"above"')
  expect(drawn).toContain('"68%"')
  expect(drawn).toContain('#DC2626')
  expect(drawn).toContain('hooks/refresh.tsx')
  expect(drawn).toContain('"ctx"')
  expect(drawn).toContain('"42%"')
  expect(drawn).not.toContain('84k/200k')
  expect(drawn).not.toContain('🟢')
  // 浮动模式下状态栏被清空，不会出现插件名前缀那一行
  expect(lines.filter(Boolean)).toEqual([])
  await ui.unmount()
})

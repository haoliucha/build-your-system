/** 一个额度窗口：five_hour / seven_day，已用百分比 0–100，重置时间 ISO 8601 */
export type Limit = { kind: string; percentUsed: number; resetsAt?: string }

/** 当前会话的 context：已用 tokens、自动压缩窗口大小（不是模型窗口）、已用百分比 0–100 */
export type Ctx = { tokens?: number; window: number; percent?: number }

declare module 'claude-code' {
  interface PluginState {
    'quota-glance': {
      /** 最近一次读到的额度窗口 */
      limits: Limit[]
      /** 当前时间（每分钟推进一次），用来算倒计时 */
      now: number
      /** 下一次自动拉取的时刻（毫秒） */
      nextAt: number
      /** 正在拉取中 */
      isBusy: boolean
      /** 当前会话 context 窗口的占用；拿到第一份读数前为 null */
      ctx: Ctx | null
    }
  }
}

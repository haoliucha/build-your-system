import type { ClientModule } from 'claude-code'

type Props = { label: string; isBusy: boolean }

/** 可点击的 ↻ 图标：左键按下就请求刷新；悬停时提亮 */
const Refresh: ClientModule<Props, { isHover: boolean }> = (props, surface) => {
  const { Text } = surface.elements
  const isHover = surface.state?.isHover ?? false

  surface.onPointer(ev => {
    if (ev.type === 'enter') surface.setState({ isHover: true })
    else if (ev.type === 'leave') surface.setState({ isHover: false })
    else if (ev.type === 'down' && ev.button === 'left' && !props.isBusy) {
      surface.post({ type: 'refresh' })
    }
  })

  return <Text dimColor={!isHover}>{props.label}</Text>
}

export default Refresh

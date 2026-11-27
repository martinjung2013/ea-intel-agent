import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { safeUrl } from '../src/api'
import { session, startIdleWatch, stopIdleWatch } from '../src/session'

describe('safeUrl — 수집 링크 XSS 차단', () => {
  it('http(s)만 허용', () => {
    expect(safeUrl('https://example.com/a')).toBe('https://example.com/a')
    expect(safeUrl('http://example.com')).toBe('http://example.com/')
  })
  it('javascript:, data:, 잘못된 값은 null', () => {
    expect(safeUrl('javascript:alert(1)')).toBeNull()
    expect(safeUrl(' JavaScript:alert(1)')).toBeNull()
    expect(safeUrl('data:text/html,<script>1</script>')).toBeNull()
    expect(safeUrl('/relative')).toBeNull()
    expect(safeUrl(null)).toBeNull()
  })
})

describe('유휴 자동 로그아웃(20분)', () => {
  beforeEach(() => { vi.useFakeTimers(); session.user = { username: 'kim' }; session.idleTtlSec = 1200 })
  afterEach(() => { stopIdleWatch(); vi.useRealTimers(); session.user = null })

  it('20분 동안 활동이 없으면 만료 콜백 호출', () => {
    const onExpire = vi.fn()
    startIdleWatch(onExpire)
    vi.advanceTimersByTime(19 * 60 * 1000)
    expect(onExpire).not.toHaveBeenCalled()
    expect(session.remainingSec).toBeLessThanOrEqual(60)
    vi.advanceTimersByTime(61 * 1000)
    expect(onExpire).toHaveBeenCalledWith('idle')
  })

  it('사용자 활동이 있으면 타이머가 초기화된다', () => {
    const onExpire = vi.fn()
    startIdleWatch(onExpire)
    vi.advanceTimersByTime(15 * 60 * 1000)
    window.dispatchEvent(new Event('keydown'))
    vi.advanceTimersByTime(15 * 60 * 1000)
    expect(onExpire).not.toHaveBeenCalled()
  })
})

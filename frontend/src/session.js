// 로그인 사용자 상태 + 유휴(20분) 자동 로그아웃
import { reactive } from 'vue'
import { api, sessionClock } from './api'

export const session = reactive({
  user: null, // { username, role, kind, idle_ttl_sec, can_execute }
  idleTtlSec: 1200,
  remainingSec: 1200,
  reason: '', // 로그인 화면에 보여줄 사유(idle | expired)
})

const ACTIVITY = ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart']
let lastActivity = Date.now()
let timer = null
let onExpire = () => {}

function markActivity() {
  lastActivity = Date.now()
  // 화면에서 활동 중인데 5분 넘게 서버 호출이 없었다면 세션을 연장(사용자 요청으로 me 호출)
  if (session.user && Date.now() - sessionClock.lastTouch > 5 * 60 * 1000) api.me().catch(() => {})
}

export function startIdleWatch(expireHandler) {
  onExpire = expireHandler
  lastActivity = Date.now()
  ACTIVITY.forEach((e) => window.addEventListener(e, markActivity, { passive: true }))
  clearInterval(timer)
  timer = setInterval(() => {
    const idle = (Date.now() - lastActivity) / 1000
    session.remainingSec = Math.max(0, Math.round(session.idleTtlSec - idle))
    if (session.user && session.remainingSec <= 0) onExpire('idle')
  }, 1000)
}

export function stopIdleWatch() {
  ACTIVITY.forEach((e) => window.removeEventListener(e, markActivity))
  clearInterval(timer)
}

export async function loadMe() {
  try {
    session.user = await api.me()
    session.idleTtlSec = session.user.idle_ttl_sec || 1200
    return session.user
  } catch {
    session.user = null
    return null
  }
}

export async function logout(reason = '') {
  try { await api.logout() } catch { /* 이미 만료 */ }
  session.user = null
  session.reason = reason
  stopIdleWatch()
}

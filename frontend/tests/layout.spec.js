// 콘솔형 레이아웃 시험(NFR-11 개정, 2026-11-29): 상단 헤더·접이식 사이드 메뉴·히어로·링크 카드
import { describe, expect, it } from 'vitest'
import { mount, RouterLinkStub } from '@vue/test-utils'
import AppHeader from '../src/components/AppHeader.vue'
import SideNav from '../src/components/SideNav.vue'
import HeroBanner from '../src/components/HeroBanner.vue'
import LinkCard from '../src/components/LinkCard.vue'
import { NAV, ROUTE_PATHS } from '../src/nav'

const stubs = { RouterLink: RouterLinkStub }

describe('메뉴 정의(nav.js) — 사이드 메뉴의 단일 원천', () => {
  it('모든 화면 경로가 메뉴에 한 번씩 있다', () => {
    const paths = NAV.flatMap((g) => (g.items ? g.items.map((i) => i.to) : [g.to]))
    expect(new Set(paths).size).toBe(paths.length)
    for (const p of ROUTE_PATHS) expect(paths).toContain(p)
  })
})

describe('AppHeader', () => {
  it('제품명·영역 선택·검색창·사용자 정보를 보여 준다', () => {
    const w = mount(AppHeader, {
      props: { user: { username: 'admin', role: 'admin' }, remaining: '19:59' },
      global: { stubs },
    })
    expect(w.find('[data-test=brand]').text()).toContain('EA Intelligence')
    expect(w.find('[data-test=area]').exists()).toBe(true)
    expect(w.find('input[type=search]').attributes('placeholder')).toContain('검색')
    expect(w.text()).toContain('19:59')
  })

  it('검색어를 입력하고 Enter를 누르면 search 이벤트를 낸다', async () => {
    const w = mount(AppHeader, { props: { user: null, remaining: '' }, global: { stubs } })
    const input = w.find('input[type=search]')
    await input.setValue('강남구 재건축')
    await input.trigger('keydown', { key: 'Enter' })
    expect(w.emitted('search')[0]).toEqual(['강남구 재건축'])
  })
})

describe('SideNav — 접이식 그룹', () => {
  it('그룹 제목을 누르면 하위 메뉴가 접히고 펼쳐진다', async () => {
    const w = mount(SideNav, { props: { current: '/' }, global: { stubs } })
    const group = w.findAll('[data-test=nav-group]').find((g) => g.text().includes('데이터'))
    expect(group.attributes('aria-expanded')).toBe('false')
    await group.trigger('click')
    expect(group.attributes('aria-expanded')).toBe('true')
    expect(w.text()).toContain('수집 문서')
  })

  it('현재 경로가 속한 그룹은 처음부터 펼쳐지고 항목이 강조된다', () => {
    const w = mount(SideNav, { props: { current: '/quality' }, global: { stubs } })
    const group = w.findAll('[data-test=nav-group]').find((g) => g.text().includes('데이터'))
    expect(group.attributes('aria-expanded')).toBe('true')
    expect(w.find('.nav-item.active').text()).toContain('데이터 품질')
  })
})

describe('HeroBanner·LinkCard', () => {
  it('히어로는 제목과 설명을 보여 준다', () => {
    const w = mount(HeroBanner, { props: { title: '인텔리전스 콘솔', subtitle: '설명' } })
    expect(w.find('h1').text()).toBe('인텔리전스 콘솔')
    expect(w.text()).toContain('설명')
  })

  it('링크 카드는 아이콘·제목·설명·링크 목록을 보여 준다', () => {
    const w = mount(LinkCard, {
      props: { icon: 'rocket', title: '시작하기', desc: '처음이라면', links: [{ to: '/rag', label: 'RAG 질의' }] },
      global: { stubs },
    })
    expect(w.find('h2').text()).toBe('시작하기')
    expect(w.find('svg').exists()).toBe(true)
    expect(w.findAllComponents(RouterLinkStub).map((l) => l.props('to'))).toEqual(['/rag'])
  })
})

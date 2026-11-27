import { describe, expect, it } from 'vitest'
import { mount, RouterLinkStub } from '@vue/test-utils'
import UseCaseCard from '../src/components/UseCaseCard.vue'
import SentimentBar from '../src/components/SentimentBar.vue'
import { USE_CASE_ORDER, USE_CASES } from '../src/constants'

describe('UseCaseCard — 원본 Use Case 문서와 동일한 UI', () => {
  it('원본 HTML의 카드 순서·클래스·태그를 유지한다', () => {
    expect(USE_CASE_ORDER.map((c) => USE_CASES[c].cls)).toEqual(['policy', 'risk', 'stakeholder', ''])
    const w = mount(UseCaseCard, { props: { code: 'POLICY' }, global: { stubs: { RouterLink: RouterLinkStub } } })
    expect(w.find('h2').text()).toBe('1. 실시간 정책 및 규제 모니터링')
    expect(w.classes()).toContain('policy')
    expect(w.findAll('.tag').map((t) => t.text())).toEqual(['AI 검색', '영향도 평가', '얼럿 시스템'])
  })

  it('실시간 지표가 있으면 건수·최근 문서를 표시한다', () => {
    const stats = { count: 7, avg_impact: 55, sentiment: { POSITIVE: 1, NEUTRAL: 2, NEGATIVE: 4 }, top_keywords: ['관세'],
      latest: [{ id: '1', title: '미중 관세', url: 'https://x', sentiment: 'NEGATIVE', impact_score: 80 }] }
    const w = mount(UseCaseCard, { props: { code: 'GEO_RISK', stats }, global: { stubs: { RouterLink: RouterLinkStub } } })
    expect(w.text()).toContain('7')
    expect(w.text()).toContain('미중 관세')
    expect(w.text()).toContain('#관세')
  })
})

describe('SentimentBar', () => {
  it('비율을 백분율로 계산한다', () => {
    const w = mount(SentimentBar, { props: { value: { POSITIVE: 1, NEUTRAL: 1, NEGATIVE: 2 } } })
    expect(w.text()).toContain('긍정 25%')
    expect(w.text()).toContain('부정 50%')
  })
  it('0건이면 0%', () => {
    const w = mount(SentimentBar, { props: { value: {} } })
    expect(w.text()).toContain('긍정 0%')
  })
})

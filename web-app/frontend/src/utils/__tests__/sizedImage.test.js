import { describe, it, expect } from 'vitest'
import { sizedImage } from '../sizedImage'

describe('sizedImage', () => {
  it('points avatar art at a resized copy', () => {
    expect(sizedImage('/avatar-images/got-imposter-b-f.png', 400)).toBe('/img/400/avatar/got-imposter-b-f.png')
  })
  it('points uploaded images at a resized copy', () => {
    expect(sizedImage('/static/uploads/store/abc.jpg', 800)).toBe('/img/800/uploads/store/abc.jpg')
    expect(sizedImage('https://sorcererssummit.com/static/uploads/banners/x.png', 1200)).toBe('/img/1200/uploads/banners/x.png')
  })
  it('points card images at a resized copy', () => {
    expect(sizedImage('/card-images/art-blaze-b-s.webp', 200)).toBe('/img/200/cards/art-blaze-b-s.webp')
  })
  it('rounds up to an allowed width', () => {
    expect(sizedImage('/avatar-images/a.png', 300)).toBe('/img/400/avatar/a.png')
    expect(sizedImage('/avatar-images/a.png', 5000)).toBe('/img/1200/avatar/a.png')
  })
  it('leaves other images alone', () => {
    expect(sizedImage('https://i.ytimg.com/vi/x/hq.jpg', 400)).toBe('https://i.ytimg.com/vi/x/hq.jpg')
    expect(sizedImage('/static/images/favicon-32.png', 96)).toBe('/static/images/favicon-32.png')
    expect(sizedImage(null, 96)).toBe(null)
  })
})

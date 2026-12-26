import { describe, it, expect } from 'vitest'
import type { Facing } from './game'
import { FACINGS, FACING_SCREEN_ANGLES } from './facing'
import { hexToPixel, type HexLayout } from './hex'
import { calculateStern, getAdjacentHex, turnLeft, turnRight } from './movementPreview'

const layout: HexLayout = { hexSize: 30, origin: { x: 0, y: 0 }, orientation: 'flat' }

describe('six hex facings', () => {
  it('has exactly the six flat-top hex directions', () => {
    expect([...FACINGS]).toEqual(['N', 'NE', 'SE', 'S', 'SW', 'NW'])
  })

  for (const col of [10, 11]) {
    for (const facing of FACINGS) {
      it(`arrow for ${facing} points from stern to bow on ${col % 2 ? 'odd' : 'even'} column`, () => {
        const bow = { col, row: 10 }
        const stern = calculateStern(bow, facing)
        const b = hexToPixel(bow, layout)
        const s = hexToPixel(stern, layout)
        const actual = (Math.atan2(b.y - s.y, b.x - s.x) * 180) / Math.PI
        const diff = ((actual - FACING_SCREEN_ANGLES[facing] + 540) % 360) - 180
        expect(Math.abs(diff)).toBeLessThan(1)
      })

      it(`neighbour ${facing} of a ${col % 2 ? 'odd' : 'even'} column is one hex away`, () => {
        const start = { col, row: 10 }
        const next = getAdjacentHex(start, facing)
        const a = hexToPixel(start, layout)
        const b = hexToPixel(next, layout)
        // Centres of neighbouring flat-top hexes are sqrt(3) * size apart
        expect(Math.hypot(b.x - a.x, b.y - a.y)).toBeCloseTo(Math.sqrt(3) * layout.hexSize, 6)
      })
    }
  }
})

describe('movement preview turn cycle matches the backend', () => {
  it('turns left N -> NW -> SW -> S -> SE -> NE -> N', () => {
    const order: Facing[] = ['N', 'NW', 'SW', 'S', 'SE', 'NE']
    order.forEach((facing, i) => {
      expect(turnLeft(facing)).toBe(order[(i + 1) % order.length])
    })
  })

  it('turn right undoes turn left for every facing', () => {
    for (const facing of FACINGS) {
      expect(turnRight(turnLeft(facing))).toBe(facing)
      expect(turnLeft(turnRight(facing))).toBe(facing)
    }
  })
})

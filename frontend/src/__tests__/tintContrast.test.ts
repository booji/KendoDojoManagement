/**
 * A tinted Badge or Button puts a status colour on a tint of itself, which is
 * easy to push below WCAG AA by editing a token (#682). These ratios come from
 * the real tokens and classes: the tint is composited over the surface it sits
 * on, as the browser does, before it is compared with the text.
 */

import { readFileSync } from "node:fs"

import { describe, expect, it } from "vitest"

import { badgeVariants } from "@/components/ui/badge"
import { buttonVariants } from "@/components/ui/button"

type Rgb = [number, number, number]
type Theme = "light" | "dark"

const AA = 4.5

// Read from disk: Vitest replaces an imported stylesheet with an empty string.
const css = readFileSync("src/index.css", "utf8")

const declarations = (selector: string): Record<string, string> => {
  const block = css.match(new RegExp(`^${selector} \\{([^}]*)\\}`, "m"))
  if (!block) throw new Error(`no ${selector} block in index.css`)
  return Object.fromEntries(
    [...block[1].matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2]])
  )
}

const root = declarations(":root")
const TOKENS: Record<Theme, Record<string, string>> = {
  light: root,
  dark: { ...root, ...declarations("\\.dark") },
}

const oklab = (theme: Theme, token: string): Rgb => {
  const value = TOKENS[theme][token]
  const m = value?.match(/^oklch\(([\d.]+) ([\d.]+) ([\d.]+)\)$/)
  if (!m) throw new Error(`--${token} is not a plain oklch() colour: ${value}`)
  const [L, C, H] = m.slice(1).map(Number)
  const h = (H * Math.PI) / 180
  return [L, C * Math.cos(h), C * Math.sin(h)]
}

/** A token as gamma-encoded sRGB, 0 to 1, clipped to the gamut. */
const srgb = (theme: Theme, token: string): Rgb => {
  const [L, a, b] = oklab(theme, token)
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3
  const encode = (linear: number): number => {
    const c = Math.min(1, Math.max(0, linear))
    return c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055
  }
  return [
    encode(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
    encode(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
    encode(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s),
  ]
}

const over = (top: Rgb, alpha: number, bottom: Rgb): Rgb =>
  top.map((c, i) => alpha * c + (1 - alpha) * bottom[i]) as Rgb

const luminance = (rgb: Rgb): number => {
  const [r, g, b] = rgb.map((c) =>
    c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  )
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

const ratio = (a: Rgb, b: Rgb): number => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

/** The surfaces a tinted element sits on. A hovered table row is `muted/50`,
 * and so is a dialog footer. */
const surfaces = (theme: Theme): Record<string, Rgb> => {
  const background = srgb(theme, "background")
  const card = srgb(theme, "card")
  const muted = srgb(theme, "muted")
  return {
    background,
    card,
    "hovered row": over(muted, 0.5, background),
    "hovered row on a card": over(muted, 0.5, card),
  }
}

/** The one text token of a variant, and each tint it can have in the theme,
 * at rest and on hover. */
const coloursOf = (classes: string, theme: Theme) => {
  const names = classes.split(/\s+/)
  const text = names.filter(
    (c) => /^text-/.test(c) && c.slice("text-".length) in TOKENS.light
  )
  const tints = names.flatMap((c) => {
    const m = c.match(/^((?:.*:)?)bg-([\w-]+)\/(\d+)$/)
    if (!m || (theme === "light" && m[1].includes("dark:"))) return []
    return [{ name: c, token: m[2], alpha: Number(m[3]) / 100 }]
  })
  if (text.length !== 1 || tints.length === 0)
    throw new Error(`expected one text token and a tint in: ${classes}`)
  return { text: text[0].slice("text-".length), tints }
}

const VARIANTS = {
  "Badge success": badgeVariants({ variant: "success" }),
  "Badge warning": badgeVariants({ variant: "warning" }),
  "Badge destructive": badgeVariants({ variant: "destructive" }),
  "Badge info": badgeVariants({ variant: "info" }),
  "Button destructive": buttonVariants({ variant: "destructive" }),
}

describe.each(["light", "dark"] as const)("%s theme", (theme) => {
  it.each(Object.entries(VARIANTS))(
    "%s text reaches AA on every tint and surface",
    (_name, classes) => {
      const { text, tints } = coloursOf(classes, theme)
      const failures = Object.entries(surfaces(theme)).flatMap(
        ([surface, below]) =>
          tints.flatMap(({ name, token, alpha }) => {
            const tint = over(srgb(theme, token), alpha, below)
            const found = ratio(srgb(theme, text), tint)
            return found < AA
              ? [`${text} with ${name} on ${surface}: ${found.toFixed(2)}`]
              : []
          })
      )
      expect(failures).toEqual([])
    }
  )

  it("keeps the text colours of the statuses apart", () => {
    // 0.02 in OKLab is about the smallest difference the eye notices between
    // two colours side by side; these are small and seen apart.
    const texts = Object.entries(VARIANTS)
      .filter(([name]) => name.startsWith("Badge"))
      .map(([, classes]) => coloursOf(classes, theme).text)
    for (const [i, a] of texts.entries())
      for (const b of texts.slice(i + 1)) {
        const [p, q] = [oklab(theme, a), oklab(theme, b)]
        const distance = Math.hypot(...p.map((v, k) => v - q[k]))
        expect(distance, `${a} and ${b}`).toBeGreaterThan(0.1)
      }
  })
})

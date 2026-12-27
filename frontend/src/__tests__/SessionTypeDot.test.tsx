/**
 * The Session Type colour dot (#674): a type with no colour gets the same
 * neutral dot wherever its Sessions are shown.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

import CalendarView from "@/components/CalendarView"
import SessionCardList from "@/components/SessionCardList"
import SessionsTable from "@/components/SessionsTable"
import SessionTypeMultiSelect from "@/components/SessionTypeMultiSelect"
import { getSessionsForRange, getSessionTypes } from "@/api/sessions"
import type { SessionInstance, SessionType } from "@/api/sessions"

vi.mock("@/api/sessions", () => ({
  getSessionTypes: vi.fn(),
  getSessionsForRange: vi.fn(),
}))

const UNCOLOURED: SessionType = { id: "t-1", name: "Keiko", colour: null }
const COLOURED: SessionType = { id: "t-2", name: "Kata", colour: "#3366ff" }
const TYPES = [UNCOLOURED, COLOURED]
const TYPE_MAP = new Map(TYPES.map((t) => [t.id, t]))

const SESSION: SessionInstance = {
  id: "s-1",
  title: "Evening Practice",
  date: "2026-09-15",
  start_time: "19:00:00",
  duration_minutes: 90,
  location: null,
  template_id: null,
  cancelled: false,
  info: null,
  coach_notes: null,
  checkin_link: "",
  checkin_window_before_minutes: null,
  checkin_window_after_minutes: null,
  attendance_count: 0,
  is_checked_in: false,
  segments: [
    {
      id: "seg-1",
      start_time: "19:00",
      duration_minutes: 90,
      title: null,
      type_ids: ["t-1", "t-2"],
    },
  ],
}

// The table hides past Sessions, so "now" has to sit before this one.
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] })
  vi.setSystemTime(new Date(2026, 8, 15, 12))
})

afterEach(() => {
  vi.useRealTimers()
})

describe.each([
  ["the calendar", <CalendarView isAdmin={false} />],
  ["the Session cards", <SessionCardList sessions={[SESSION]} typeMap={TYPE_MAP} role="member" />],
  ["the Sessions table", <SessionsTable sessions={[SESSION]} typeMap={TYPE_MAP} isAdmin={false} />],
  [
    "the Session Type picker",
    <SessionTypeMultiSelect options={TYPES} selectedIds={["t-1", "t-2"]} onChange={() => {}} />,
  ],
])("Session Type dots in %s", (_place, element) => {
  it("shows the type's colour, or the neutral fallback when it has none", async () => {
    vi.mocked(getSessionTypes).mockResolvedValue(TYPES)
    vi.mocked(getSessionsForRange).mockResolvedValue([SESSION])
    render(<MemoryRouter>{element}</MemoryRouter>)

    const [uncoloured, coloured] = await screen.findAllByTestId("colour-dot")
    expect(uncoloured.style.backgroundColor).toBe("var(--muted-foreground)")
    expect(coloured).toHaveStyle({ backgroundColor: "#3366ff" })
  })
})

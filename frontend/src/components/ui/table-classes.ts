/**
 * Classes that keep a table's row actions in view from 768px up, where the
 * sidebar leaves the least room (#684, #704). See "Tables" in
 * CODING_STANDARDS.md.
 */

/** A column that appears once there is room for it. */
export const FROM_LG = "hidden lg:table-cell"
export const FROM_XL = "hidden xl:table-cell"

/** Free text: one long word would otherwise push the row's actions out of view. */
export const WRAP_ANYWHERE = "whitespace-normal wrap-anywhere"

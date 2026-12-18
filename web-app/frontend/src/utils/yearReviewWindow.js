// Year in Review is open in December (that year so far) and January (the year
// just ended), same rule as services/year_review.review_year on the server.
export function reviewYearFor(date = new Date()) {
  const month = date.getUTCMonth()
  if (month === 11) return date.getUTCFullYear()
  if (month === 0) return date.getUTCFullYear() - 1
  return null
}

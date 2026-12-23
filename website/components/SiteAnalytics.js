'use client'

import { Analytics } from '@vercel/analytics/next'

// Emailed links carry one-time tokens in the query string; never send it to analytics.
const withoutQuery = (event) => ({ ...event, url: event.url.split(/[?#]/)[0] })

export default function SiteAnalytics() {
  return <Analytics beforeSend={withoutQuery} />
}

'use client';

import {
  ArrowRight,
  BrainCircuit,
  ChevronRight,
  Code2,
  Fingerprint,
  ShieldCheck,
  Workflow,
} from 'lucide-react';
import SiteNav from '../components/chrome/SiteNav';
import SiteSearch from '../components/chrome/SiteSearch';
import { BOTS, formatDate } from '../components/demo/bots';

const DETECTION_ROWS = [
  { icon: Fingerprint, title: 'Behavioral Intelligence', meta: 'Silent verification', tags: ['invisible', 'real-time'], href: '/docs#security' },
  { icon: BrainCircuit, title: 'Adaptive Risk Engine', meta: 'ML-powered scoring', tags: ['AI', '+4'], href: '/docs#api' },
];

const DEVELOPER_ROWS = [
  { icon: Code2, title: 'Client SDK', meta: 'Install in minutes', count: '5 frameworks', href: '/docs#client' },
  { icon: Workflow, title: 'Server Verification', meta: 'One secure endpoint', count: '9 languages', href: '/docs#server' },
];

export default function LandingPage() {
  return (
    <main className="vp-home">
      <div className="vp-aurora" aria-hidden="true" />
      <div className="vp-network" aria-hidden="true">
        {Array.from({ length: 22 }).map((_, index) => <i key={index} />)}
      </div>

      <SiteNav />

      <section className="vp-hero">
        <div className="vp-eyebrow"><span /> INTELLIGENCE FOR THE MODERN WEB</div>
        <h1>Bot protection<br />people never notice.</h1>
        <p>
          Tired of making real people prove they're human? VeilProof does it for you — silently,
          invisibly, in the background. No puzzles. No &quot;click the traffic lights.&quot; No
          annoyed users bouncing off your signup page.
          <strong>And when it isn&apos;t sure, it tells you, instead of blocking a customer.</strong>
        </p>

        <SiteSearch variant="hero" placeholder="Search docs, SDKs, integrations..." />

        <div className="vp-quick-links">
          <a href="/demo">Test yourself against a bot</a>
          <a href="/docs#start">Quick start</a>
          <a href="/docs#client">React SDK</a>
          <a href="/docs#api">API reference</a>
        </div>
      </section>

      <section className="vp-showcase" id="features">
        <div className="vp-showcase-art">
          <div className="vp-orbit vp-orbit-one" />
          <div className="vp-orbit vp-orbit-two" />
          <div className="vp-shield-core">
            <img src="/veilproof-mark.png" alt="VeilProof" className="vp-shield-logo" />
          </div>
          <span className="vp-float-dot dot-one" />
          <span className="vp-float-dot dot-two" />
          <span className="vp-float-dot dot-three" />
        </div>
        <div className="vp-showcase-copy">
          <h2>See it judge you, then a bot.</h2>
          <p>
            VeilProof looks at how the pointer moves, how keys are pressed and whether a script is
            driving the browser. A shared Wi-Fi, a VPN or a phone is never enough to block someone.
          </p>
          <a href="/demo">Try the live demo <ArrowRight /></a>
        </div>
        {BOTS.length > 0 && (
          <a href="/demo#results" className="vp-score-card">
            <span className="vp-score-head"><span>Our last bot test</span><span>{formatDate(BOTS[0].date)}</span></span>
            {BOTS.map((bot) => (
              <span className="vp-test-row" key={bot.id}>
                <span>{bot.name}</span>
                <span>{bot.blocked} of {bot.runs} blocked</span>
              </span>
            ))}
          </a>
        )}
      </section>

      <section className="vp-catalog" id="platform">
        <CatalogColumn
          title="Protect every interaction"
          subtitle="Real-time intelligence, zero user friction"
          icon={ShieldCheck}
          rows={DETECTION_ROWS}
        />
        <CatalogColumn
          title="Built for developers"
          subtitle="Ship production-ready protection fast"
          icon={Code2}
          rows={DEVELOPER_ROWS}
        />
      </section>
    </main>
  );
}

function CatalogColumn({ title, subtitle, icon: Icon, rows }) {
  return (
    <div className="vp-catalog-column">
      <div className="vp-section-heading">
        <div>
          <h3>{title}</h3>
          <p>{subtitle}</p>
        </div>
        <Icon />
      </div>
      <div className="vp-product-list">
        {rows.map(({ icon: RowIcon, title: rowTitle, meta, tags, count, href }) => (
          <a href={href} className="vp-product-row" key={rowTitle}>
            <span className="vp-product-icon"><RowIcon /></span>
            <span className="vp-product-name"><strong>{rowTitle}</strong><small>{meta}</small></span>
            {tags && <span className="vp-tags">{tags.map((tag) => <i key={tag}>{tag}</i>)}</span>}
            {count && <span className="vp-count">{count}</span>}
            <ChevronRight className="vp-chevron" />
          </a>
        ))}
      </div>
    </div>
  );
}

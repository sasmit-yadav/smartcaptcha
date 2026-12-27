import SiteNav from '../../components/chrome/SiteNav';
import SiteFooter from '../../components/chrome/SiteFooter';
import YouVsBot from '../../components/demo/YouVsBot';
import BotResults from '../../components/demo/BotResults';

export const metadata = {
  title: 'You vs. the bots — VeilProof live demo',
  description: 'Fill in a form next to a recorded bot. VeilProof judges both of you and shows why. No sign-up.',
};

export default function DemoPage() {
  return (
    <div className="interior-shell min-h-screen bg-canvas text-ink">
      <SiteNav active="Live demo" />
      <main className="max-w-[1280px] mx-auto px-4 sm:px-6 py-10 sm:py-14">
        <header className="max-w-2xl">
          <h1 className="text-3xl sm:text-4xl font-bold tracking-tight">You vs. the bots</h1>
          <p className="mt-4 text-mute leading-relaxed">
            You fill in a short form. A real bot filled in the same one, and we recorded it. The same
            detector judges you both, and tells you what gave the answer away.
          </p>
        </header>
        <YouVsBot />
        <BotResults />
      </main>
      <SiteFooter />
    </div>
  );
}

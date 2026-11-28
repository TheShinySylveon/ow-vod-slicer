import ExternalLinkButton from "./ExternalLinkButton";
import GuideStep from "./GuideStep";
import GuideCallout from "./GuideCallout";

/** Setup wizard step 3: configure (and publish) the OAuth consent screen. */
export default function ConsentScreenStep({ openLink }) {
  return (
    <div className="py-2 space-y-4">
      <p className="text-sm text-slate-400">
        Google needs a login screen for when you sign in. We'll set up a simple one.
      </p>

      <div className="space-y-3">
        <GuideStep number="1">
          Open the consent screen settings:
          <div className="mt-2">
            <ExternalLinkButton href="https://console.cloud.google.com/apis/credentials/consent" openLink={openLink}>
              Open consent screen
            </ExternalLinkButton>
          </div>
        </GuideStep>
        <GuideStep number="2">
          If asked to choose a user type, pick <strong className="text-slate-100">External</strong> and click{" "}
          <strong className="text-slate-100">Create</strong>.
        </GuideStep>
        <GuideStep number="3">
          Fill in the required fields:
          <ul className="mt-1.5 ml-1 space-y-1 text-slate-400">
            <li>
              • <strong className="text-slate-300">App name:</strong> anything (e.g. "OW VOD Slicer")
            </li>
            <li>
              • <strong className="text-slate-300">User support email:</strong> pick your email from the dropdown
            </li>
            <li>
              • <strong className="text-slate-300">Developer email:</strong> type your email again at the bottom
            </li>
          </ul>
        </GuideStep>
        <GuideStep number="4">
          Click <strong className="text-slate-100">Save and Continue</strong> through the rest of the pages. You don't
          need to change anything else — just keep clicking Save and Continue until you're done.
        </GuideStep>
        <GuideStep number="5">
          On the final summary page, scroll down and click <strong className="text-slate-100">Back to Dashboard</strong>.
        </GuideStep>
        <GuideStep number="6">
          <strong className="text-yellow-300">Important:</strong> Click{" "}
          <strong className="text-slate-100">Publish App</strong> on the consent screen dashboard, then confirm. This
          sounds scary but it just means your app isn't stuck in "testing" mode (which limits how long your login
          lasts).
        </GuideStep>
      </div>

      <GuideCallout variant="warning">
        <strong>If you skip "Publish App"</strong>, your YouTube connection will expire every 7 days and you'll have to
        reconnect. Publishing doesn't make anything public — only your own Google account will use it.
      </GuideCallout>
    </div>
  );
}

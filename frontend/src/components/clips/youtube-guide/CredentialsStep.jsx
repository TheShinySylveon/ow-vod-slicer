import ExternalLinkButton from "./ExternalLinkButton";
import GuideStep from "./GuideStep";
import CopyableUrl from "./CopyableUrl";

/** Setup wizard step 4: create the OAuth client ID and secret. */
export default function CredentialsStep({ openLink }) {
  return (
    <div className="py-2 space-y-4">
      <p className="text-sm text-slate-400">
        Last step on Google's side — we need to create the two keys that let this app talk to YouTube.
      </p>

      <div className="space-y-3">
        <GuideStep number="1">
          Open the credentials page:
          <div className="mt-2">
            <ExternalLinkButton href="https://console.cloud.google.com/apis/credentials" openLink={openLink}>
              Open credentials page
            </ExternalLinkButton>
          </div>
        </GuideStep>
        <GuideStep number="2">
          Click <strong className="text-slate-100">+ Create Credentials</strong> at the top, then pick{" "}
          <strong className="text-slate-100">OAuth client ID</strong>.
        </GuideStep>
        <GuideStep number="3">
          For <strong className="text-slate-100">Application type</strong>, choose{" "}
          <strong className="text-slate-100">Web application</strong>.
        </GuideStep>
        <GuideStep number="4">Give it a name (e.g. "OW VOD Slicer").</GuideStep>
        <GuideStep number="5">
          Under <strong className="text-slate-100">Authorized redirect URIs</strong>, click{" "}
          <strong className="text-slate-100">+ Add URI</strong> and paste this exact URL:
          <CopyableUrl url="http://localhost:8000/api/youtube/callback" />
        </GuideStep>
        <GuideStep number="6">
          Click <strong className="text-slate-100">Create</strong>.
        </GuideStep>
        <GuideStep number="7">
          A popup will show your <strong className="text-slate-100">Client ID</strong> and{" "}
          <strong className="text-slate-100">Client Secret</strong>.{" "}
          <strong className="text-yellow-300">Keep this window open</strong> — you'll paste these on the next screen.
        </GuideStep>
      </div>
    </div>
  );
}

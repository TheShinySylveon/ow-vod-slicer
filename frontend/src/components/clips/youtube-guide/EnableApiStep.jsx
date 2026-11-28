import ExternalLinkButton from "./ExternalLinkButton";
import GuideStep from "./GuideStep";

/** Setup wizard step 2: enable the YouTube Data API. */
export default function EnableApiStep({ openLink }) {
  return (
    <div className="py-2 space-y-4">
      <p className="text-sm text-slate-400">Now we need to turn on the YouTube upload feature for your project.</p>

      <div className="space-y-3">
        <GuideStep number="1">
          Open the YouTube API page:
          <div className="mt-2">
            <ExternalLinkButton
              href="https://console.cloud.google.com/apis/library/youtube.googleapis.com"
              openLink={openLink}
            >
              Open YouTube API page
            </ExternalLinkButton>
          </div>
        </GuideStep>
        <GuideStep number="2">
          Make sure your project name is shown at the top of the page (next to the Google Cloud logo).
        </GuideStep>
        <GuideStep number="3">
          Click the big blue <strong className="text-slate-100">Enable</strong> button.
        </GuideStep>
        <GuideStep number="4">Wait a moment — you'll be redirected to a dashboard. That means it worked!</GuideStep>
      </div>
    </div>
  );
}

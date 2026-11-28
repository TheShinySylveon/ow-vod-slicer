import ExternalLinkButton from "./ExternalLinkButton";
import GuideStep from "./GuideStep";
import GuideCallout from "./GuideCallout";

/** Setup wizard step 1: create a Google Cloud project. */
export default function CreateProjectStep({ openLink }) {
  return (
    <div className="py-2 space-y-4">
      <p className="text-sm text-slate-400">
        First, we need a "project" in Google Cloud. It's free and just takes a few clicks.
      </p>

      <div className="space-y-3">
        <GuideStep number="1">
          Open the Google Cloud Console:
          <div className="mt-2">
            <ExternalLinkButton href="https://console.cloud.google.com/projectcreate" openLink={openLink}>
              Open Google Cloud
            </ExternalLinkButton>
          </div>
        </GuideStep>
        <GuideStep number="2">
          For <strong className="text-slate-100">Project name</strong>, type anything you like — for example{" "}
          <code className="px-1.5 py-0.5 bg-slate-800 rounded text-purple-300 text-xs">OW VOD Slicer</code>
        </GuideStep>
        <GuideStep number="3">
          Leave everything else as-is and click <strong className="text-slate-100">Create</strong>.
        </GuideStep>
        <GuideStep number="4">
          Wait a few seconds until you see a notification that the project was created. Google may automatically switch
          to it — if not, select it from the dropdown at the top of the page.
        </GuideStep>
      </div>

      <GuideCallout variant="info">
        If you already have a Google Cloud project you want to reuse, that's fine — just make sure it's selected at the
        top of the page and skip to the next step.
      </GuideCallout>
    </div>
  );
}

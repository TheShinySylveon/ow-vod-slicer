import { useEffect, useState } from "react";
import { LoaderCircle } from "lucide-react";
import {
  getAnthropicKeyStatus,
  getClipTemplates,
  getCreatorProfile,
  getGlobalOutro,
  getYouTubePrivacy,
} from "../api/client";
import AnthropicKeySection from "../components/settings/AnthropicKeySection";
import CreatorProfileSection from "../components/settings/CreatorProfileSection";
import ClipTemplatesSection from "../components/settings/ClipTemplatesSection";
import YouTubeDefaultsSection from "../components/settings/YouTubeDefaultsSection";
import DefaultOutroSection from "../components/settings/DefaultOutroSection";

const DEFAULT_TITLE_TEMPLATE = "{hero} on {map} - {result}";

export default function Settings() {
  const [loading, setLoading] = useState(true);
  const [settings, setSettings] = useState(null);

  useEffect(() => {
    (async () => {
      try {
        // allSettled so one failing endpoint doesn't block the rest of the page
        const [keyResult, profileResult, templatesResult, privacyResult, outroResult] =
          await Promise.allSettled([
            getAnthropicKeyStatus(),
            getCreatorProfile(),
            getClipTemplates(),
            getYouTubePrivacy(),
            getGlobalOutro(),
          ]);

        setSettings({
          keyStatus:
            keyResult.status === "fulfilled" ? keyResult.value.data : { configured: false, key_preview: "" },
          profile:
            profileResult.status === "fulfilled"
              ? {
                  channel_name: profileResult.value.data.channel_name || "",
                  youtube_url: profileResult.value.data.youtube_url || "",
                  twitch_url: profileResult.value.data.twitch_url || "",
                  twitter_url: profileResult.value.data.twitter_url || "",
                  discord_url: profileResult.value.data.discord_url || "",
                }
              : {
                  channel_name: "",
                  youtube_url: "",
                  twitch_url: "",
                  twitter_url: "",
                  discord_url: "",
                },
          templates:
            templatesResult.status === "fulfilled"
              ? {
                  title_template: templatesResult.value.data.title_template || DEFAULT_TITLE_TEMPLATE,
                  description_template: templatesResult.value.data.description_template || "",
                  default_tags: templatesResult.value.data.default_tags || "",
                }
              : {
                  title_template: DEFAULT_TITLE_TEMPLATE,
                  description_template: "",
                  default_tags: "",
                },
          privacy: (privacyResult.status === "fulfilled" && privacyResult.value.data.privacy) || "unlisted",
          outroConfigured: (outroResult.status === "fulfilled" && outroResult.value.data.configured) || false,
          outroFilename: (outroResult.status === "fulfilled" && outroResult.value.data.filename) || "",
        });
      } catch (err) {
        console.error("Failed to load settings:", err);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  if (loading || !settings) {
    return (
      <div className="max-w-2xl mx-auto px-4 py-12 text-center">
        <LoaderCircle className="animate-spin text-purple-400 mx-auto" size={32} />
      </div>
    );
  }

  return (
    <div className="max-w-2xl mx-auto px-4 py-8 space-y-6">
      <h1 className="text-2xl font-bold text-slate-100 mb-6">Settings</h1>
      <AnthropicKeySection keyStatus={settings.keyStatus} />
      <CreatorProfileSection initialProfile={settings.profile} />
      <ClipTemplatesSection initialTemplates={settings.templates} />
      <YouTubeDefaultsSection initialPrivacy={settings.privacy} />
      <DefaultOutroSection initialConfigured={settings.outroConfigured} initialFilename={settings.outroFilename} />
    </div>
  );
}

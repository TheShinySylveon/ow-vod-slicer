import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  ChevronDown,
  ChevronUp,
  CircleAlert,
  CircleCheckBig,
  Copy,
  Download,
  ExternalLink,
  Film,
  LoaderCircle,
  Map as MapIcon,
  PackageOpen,
  Play,
  Plug,
  Shield,
  Trophy,
  Unplug,
  Upload,
  WandSparkles,
  X,
} from "lucide-react";
import api, {
  batchGenerateClipMetadata,
  bulkUpdateMetadata,
  connectYouTube,
  disconnectYouTube,
  downloadClip,
  getClipPreviewUrl,
  getJob,
  getVideoPresignedUrl,
  getYouTubePrivacy,
  getYouTubeStatus,
  getYouTubeUploadStatus,
  uploadAllToYouTube,
} from "../api/client";
import { useToast } from "../components/Toast";
import YoutubeIcon from "../components/YoutubeIcon";
import StepProgress from "../components/StepProgress";
import HelpTooltip from "../components/HelpTooltip";
import { CardSkeleton } from "../components/ui";
import { formatDuration } from "../utils/time";
import ClipMetadataEditor from "../components/clips/ClipMetadataEditor";
import ThumbnailGeneratorModal from "../components/clips/ThumbnailGeneratorModal";
import YouTubeSetupWizard from "../components/clips/youtube-guide/YouTubeSetupWizard";

/** Final step of the workflow: review rendered clips, edit YouTube metadata, upload or download. */
export default function Clips() {
  const { id: jobId } = useParams();
  const toast = useToast();

  const [expandedClipId, setExpandedClipId] = useState(null);
  const [thumbnailClip, setThumbnailClip] = useState(null);
  const [savingClipId, setSavingClipId] = useState(null);
  const [autoFillingAll, setAutoFillingAll] = useState(false);
  const [previewClip, setPreviewClip] = useState(null);
  const [previewUrl, setPreviewUrl] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewWithOutro, setPreviewWithOutro] = useState(false);
  const [youtubeConfigured, setYoutubeConfigured] = useState(false);
  const [youtubeConnected, setYoutubeConnected] = useState(false);
  const [youtubeStatusLoading, setYoutubeStatusLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState(null);
  const [showSetupWizard, setShowSetupWizard] = useState(false);
  const [youtubePrivacy, setYoutubePrivacy] = useState("unlisted");
  // Timers for polling the YouTube connection after starting OAuth
  const connectPollRef = useRef({ interval: null, timeout: null });

  // Clear any pending connection polling on unmount
  useEffect(
    () => () => {
      if (connectPollRef.current.interval) clearInterval(connectPollRef.current.interval);
      if (connectPollRef.current.timeout) clearTimeout(connectPollRef.current.timeout);
    },
    [],
  );

  const {
    data: jobData,
    isLoading,
    isError,
    refetch,
  } = useQuery({ queryKey: ["job", jobId], queryFn: async () => (await getJob(jobId)).data });

  const loadYouTubeStatus = useCallback(async () => {
    try {
      const [statusResult, privacyResult] = await Promise.allSettled([getYouTubeStatus(), getYouTubePrivacy()]);
      if (statusResult.status === "fulfilled") {
        setYoutubeConnected(statusResult.value.data.connected);
        setYoutubeConfigured(statusResult.value.data.configured);
      }
      if (privacyResult.status === "fulfilled") {
        setYoutubePrivacy(privacyResult.value.data.privacy || "unlisted");
      }
    } catch {
      setYoutubeConnected(false);
      setYoutubeConfigured(false);
    } finally {
      setYoutubeStatusLoading(false);
    }
  }, []);

  useEffect(() => {
    loadYouTubeStatus();
  }, [loadYouTubeStatus]);

  // Poll upload progress while a YouTube upload is running
  useEffect(() => {
    if (!uploading) return;
    const interval = setInterval(async () => {
      try {
        const res = await getYouTubeUploadStatus(jobId);
        setUploadStatus(res.data);
        if (
          res.data.clips?.every(
            (clip) => clip.youtube_upload_status === "done" || clip.youtube_upload_status === "error",
          )
        ) {
          setUploading(false);
          refetch();
          toast.success("YouTube upload complete!");
        }
      } catch {}
    }, 3000);
    return () => clearInterval(interval);
  }, [uploading, jobId, refetch, toast]);

  const job = jobData;
  const clips = useMemo(
    () => [...(job?.clips || [])].sort((a, b) => a.order_index - b.order_index),
    [job?.clips],
  );

  /** Open (or close, if already open) the inline video preview for a clip. */
  const togglePreview = async (clip, withOutro = false) => {
    if (previewClip?.id === clip.id && previewWithOutro === withOutro) {
      setPreviewClip(null);
      setPreviewUrl(null);
      return;
    }
    setPreviewClip(clip);
    setPreviewUrl(null);
    setPreviewLoading(true);
    setPreviewWithOutro(withOutro);
    try {
      if (clip.output_url && !withOutro) setPreviewUrl(await getVideoPresignedUrl(clip.output_url));
      else setPreviewUrl(getClipPreviewUrl(clip.id, withOutro));
    } catch {
      toast.error("Failed to load clip preview");
      setPreviewClip(null);
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleSaveMetadata = useCallback(
    async (metadata) => {
      setSavingClipId(metadata.clip_id);
      try {
        await api.put(`/clips/${metadata.clip_id}/metadata`, {
          title: metadata.title,
          description: metadata.description,
          tags: metadata.tags,
        });
        toast.success("Metadata saved!");
        refetch();
      } catch (err) {
        toast.error(`Failed to save: ${err.message}`);
      } finally {
        setSavingClipId(null);
      }
    },
    [refetch, toast],
  );

  /** Copy one clip's description & tags onto every other clip. */
  const handleApplyToAll = useCallback(
    async (sourceClip) => {
      try {
        const updates = clips
          .filter((clip) => clip.id !== sourceClip.id)
          .map((clip) => ({
            clip_id: clip.id,
            description: sourceClip.description,
            tags: sourceClip.tags,
          }));
        if (updates.length === 0) return;
        await api.put("/clips/bulk/metadata", { clips: updates });
        toast.success(`Description & tags copied to ${updates.length} other clips`);
        refetch();
      } catch (err) {
        toast.error(`Failed to copy: ${err.message}`);
      }
    },
    [clips, refetch, toast],
  );

  const handleAutoFillAll = useCallback(async () => {
    setAutoFillingAll(true);
    try {
      const eligibleClips = clips.filter((clip) => clip.hero || clip.map_name);
      if (eligibleClips.length === 0) {
        toast.info("No clips with detected hero/map to auto-fill.");
        return;
      }
      const updates = (
        await batchGenerateClipMetadata(
          eligibleClips.map((clip) => ({
            clip_id: String(clip.id),
            hero: clip.hero || null,
            map_name: clip.map_name || null,
            game_result: clip.game_result || null,
            game_number: clip.order_index == null ? null : clip.order_index + 1,
          })),
        )
      ).data.results.map((result) => ({
        clip_id: result.clip_id,
        title: result.title,
        description: result.description,
        tags: result.tags,
      }));
      await bulkUpdateMetadata(updates);
      toast.success(`Auto-filled metadata for ${updates.length} clips!`);
      refetch();
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message || "Unknown error";
      toast.error(`Auto-fill failed: ${typeof detail == "string" ? detail : JSON.stringify(detail)}`);
    } finally {
      setAutoFillingAll(false);
    }
  }, [clips, refetch, toast]);

  const handleDownloadAll = useCallback(() => {
    const baseURL = api.defaults.baseURL || "/api";
    const link = document.createElement("a");
    link.href = `${baseURL}/jobs/${jobId}/download/zip`;
    link.download = "";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  }, [jobId]);

  const handleConnectYouTube = async () => {
    if (!youtubeConfigured) {
      setShowSetupWizard(true);
      return;
    }
    try {
      const res = await connectYouTube();
      if (res.data.auth_url) {
        window.open(res.data.auth_url, "_blank", "width=600,height=700");
        toast.info("Sign in with Google in the new window, then come back here.");
        // Poll until the backend reports the account is connected (gives up after 5 minutes)
        const interval = setInterval(async () => {
          try {
            if ((await getYouTubeStatus()).data.connected) {
              setYoutubeConnected(true);
              clearInterval(interval);
              clearTimeout(connectPollRef.current.timeout);
              connectPollRef.current = { interval: null, timeout: null };
              toast.success("YouTube connected!");
            }
          } catch {}
        }, 2000);
        connectPollRef.current = {
          interval,
          timeout: setTimeout(() => {
            clearInterval(interval);
            connectPollRef.current = { interval: null, timeout: null };
          }, 300000),
        };
      }
    } catch (err) {
      toast.error(`Failed to connect YouTube: ${err.message}`);
    }
  };

  const handleDisconnectYouTube = async () => {
    try {
      await disconnectYouTube();
      setYoutubeConnected(false);
      toast.info("YouTube disconnected.");
    } catch (err) {
      toast.error(`Failed to disconnect: ${err.message}`);
    }
  };

  const handleSetupComplete = () => {
    setShowSetupWizard(false);
    setYoutubeConfigured(true);
    toast.success('YouTube setup complete! Click "Connect YouTube" to sign in.');
  };

  const handleUploadAll = async () => {
    if (!youtubeConnected) {
      toast.error("Connect YouTube first.");
      return;
    }
    setUploading(true);
    setUploadStatus(null);
    try {
      await uploadAllToYouTube(jobId, youtubePrivacy);
      toast.info("Upload started — clips are being uploaded to YouTube...");
    } catch (err) {
      setUploading(false);
      toast.error(`Upload failed: ${err.message}`);
    }
  };

  /** Live upload status for a clip from the current upload poll, if any. */
  const getClipUploadStatus = useCallback(
    (clipId) => {
      if (uploadStatus?.clips) {
        const status = uploadStatus.clips.find((c) => c.clip_id === clipId);
        if (status) return status;
      }
      return null;
    },
    [uploadStatus],
  );

  const renderYouTubeStatus = (clip) => {
    const liveStatus = getClipUploadStatus(clip.id);
    const videoId = liveStatus?.youtube_video_id || clip.youtube_video_id;
    const status = liveStatus?.status || clip.youtube_upload_status;
    const uploadError = liveStatus?.error || clip.youtube_upload_error;

    if (status === "done" && videoId) {
      return (
        <a
          href={`https://youtube.com/watch?v=${videoId}`}
          target="_blank"
          rel="noopener noreferrer"
          className="flex items-center gap-1 text-xs text-red-400 hover:text-red-300 transition-colors"
          title="View on YouTube"
        >
          <YoutubeIcon size={12} />
          <span>YouTube</span>
          <ExternalLink size={10} />
        </a>
      );
    }
    if (status === "uploading") {
      return (
        <span className="flex items-center gap-1 text-xs text-yellow-400">
          <LoaderCircle size={12} className="animate-spin" />
          Uploading to YT...
        </span>
      );
    }
    if (status === "error") {
      return (
        <span className="flex items-center gap-1 text-xs text-red-400" title={uploadError || "Upload failed"}>
          <CircleAlert size={12} />
          YT upload failed
        </span>
      );
    }
    return null;
  };

  return (
    <div className="max-w-6xl mx-auto px-4 py-8">
      <StepProgress currentStep={4} />

      {/* Header */}
      <div className="flex items-center justify-between mt-8 mb-6">
        <div>
          <Link
            to={`/jobs/${jobId}`}
            className="flex items-center gap-1 text-sm text-slate-500 hover:text-slate-300 transition-colors mb-2"
          >
            <ArrowLeft size={14} />
            Back to review
          </Link>
          <h2 className="text-2xl font-bold text-slate-100">Your Clips</h2>
          <p className="text-sm text-slate-500 mt-1">
            {clips.length} {clips.length === 1 ? "game" : "games"} ready to go
            <HelpTooltip text="Add titles, descriptions, and tags — then upload directly to YouTube or download as files." />
          </p>
        </div>

        <div className="flex items-center gap-2">
          {!youtubeStatusLoading &&
            (youtubeConnected ? (
              <div className="flex items-center gap-2">
                <span className="flex items-center gap-1 text-xs text-green-400">
                  <Plug size={14} /> YouTube
                </span>
                <button
                  onClick={handleDisconnectYouTube}
                  className="p-2 hover:bg-slate-700 rounded-lg text-slate-500 hover:text-red-400 transition-colors"
                  title="Disconnect YouTube"
                >
                  <Unplug size={16} />
                </button>
              </div>
            ) : youtubeConfigured ? (
              <button
                onClick={handleConnectYouTube}
                className="flex items-center gap-2 px-3 py-2 bg-red-600/80 hover:bg-red-500 text-white text-sm font-medium rounded-lg transition-colors"
                title="Sign in with Google to connect YouTube"
              >
                <YoutubeIcon size={16} />
                Connect YouTube
              </button>
            ) : (
              <button
                onClick={() => setShowSetupWizard(true)}
                className="flex items-center gap-2 px-3 py-2 bg-slate-700 hover:bg-slate-600 text-slate-300 text-sm font-medium rounded-lg transition-colors"
                title="Set up YouTube uploads (5 min)"
              >
                <YoutubeIcon size={16} />
                Set Up YouTube
              </button>
            ))}

          {youtubeConnected && (
            <button
              onClick={handleUploadAll}
              disabled={clips.length === 0 || uploading}
              className="flex items-center gap-2 px-4 py-2 bg-red-600 hover:bg-red-500 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50"
            >
              {uploading ? (
                <>
                  <LoaderCircle size={18} className="animate-spin" />
                  Uploading...
                </>
              ) : (
                <>
                  <Upload size={18} />
                  Upload All to YouTube
                </>
              )}
            </button>
          )}

          <button
            onClick={handleAutoFillAll}
            disabled={clips.length === 0 || autoFillingAll}
            className="flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50"
            title="Generate titles, descriptions & tags for all clips from your templates"
          >
            {autoFillingAll ? (
              <>
                <LoaderCircle size={18} className="animate-spin" />
                Auto-filling...
              </>
            ) : (
              <>
                <WandSparkles size={18} />
                Auto-fill All
              </>
            )}
          </button>

          <button
            onClick={handleDownloadAll}
            disabled={clips.length === 0}
            className="flex items-center gap-2 px-4 py-2 bg-green-600 hover:bg-green-500 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50"
          >
            <PackageOpen size={18} />
            Download All (.zip)
          </button>
        </div>
      </div>

      {/* YouTube upload progress */}
      {uploading && uploadStatus && (
        <div className="bg-red-500/5 border border-red-500/20 rounded-xl p-4 mb-4">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-medium text-red-300 flex items-center gap-2">
              <LoaderCircle size={16} className="animate-spin" />
              Uploading to YouTube...
            </span>
            <span className="text-xs text-slate-500 font-mono">
              {uploadStatus.uploaded || 0}/{uploadStatus.total || clips.length} done
            </span>
          </div>
          <div className="h-1.5 bg-slate-800 rounded-full overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-red-600 to-red-400 rounded-full transition-all duration-500"
              style={{
                width: `${uploadStatus.total ? ((uploadStatus.uploaded || 0) / uploadStatus.total) * 100 : 0}%`,
              }}
            />
          </div>
        </div>
      )}

      {isError ? (
        <div className="bg-red-500/10 border border-red-500/30 rounded-xl p-5 flex gap-3">
          <CircleAlert className="text-red-400 shrink-0" size={24} />
          <div>
            <h3 className="font-bold text-red-300">Couldn't load clips</h3>
            <p className="text-red-200/70 text-sm">Try refreshing the page.</p>
          </div>
        </div>
      ) : isLoading ? (
        <div className="grid gap-4 md:grid-cols-2">
          {[1, 2, 3, 4].map((n) => (
            <CardSkeleton key={n} />
          ))}
        </div>
      ) : (
        <div className="space-y-4">
          {clips.map((clip, index) => {
            const isExpanded = expandedClipId === clip.id;
            const isReady = clip.status === "done";
            const isPreviewing = previewClip?.id === clip.id;

            return (
              <div
                key={clip.id}
                className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden transition-all"
              >
                <div className="flex items-center gap-4 p-4">
                  {/* Thumbnail / preview toggle */}
                  <div
                    className="w-32 h-20 bg-slate-800 rounded-lg overflow-hidden shrink-0 cursor-pointer relative group"
                    onClick={() => togglePreview(clip)}
                  >
                    {clip.thumbnail_url ? (
                      <img src={clip.thumbnail_url} alt="Thumbnail" className="w-full h-full object-cover" />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-slate-600">
                        <YoutubeIcon size={24} />
                      </div>
                    )}
                    {(isReady || clip.start_ts != null) && (
                      <div
                        className={`absolute inset-0 bg-black/40 flex items-center justify-center transition-opacity ${isPreviewing ? "opacity-100" : "opacity-0 group-hover:opacity-100"}`}
                      >
                        {isPreviewing ? (
                          <X size={18} className="text-white" />
                        ) : (
                          <Play size={22} className="text-white fill-white" />
                        )}
                      </div>
                    )}
                  </div>

                  {/* Info */}
                  <div className="flex-1 min-w-0">
                    <h3 className="text-base font-semibold text-slate-200 truncate">
                      {clip.title || clip.ai_title || `Game ${index + 1}`}
                    </h3>
                    <div className="flex items-center gap-2 flex-wrap text-xs mt-1.5">
                      <span className="text-slate-500">{formatDuration(clip.end_ts - clip.start_ts)}</span>
                      {clip.hero && (
                        <span className="flex items-center gap-1 px-1.5 py-0.5 bg-blue-500/15 border border-blue-500/25 rounded-full text-blue-300">
                          <Shield size={10} />
                          {clip.hero}
                        </span>
                      )}
                      {clip.map_name && (
                        <span className="flex items-center gap-1 px-1.5 py-0.5 bg-emerald-500/15 border border-emerald-500/25 rounded-full text-emerald-300">
                          <MapIcon size={10} />
                          {clip.map_name}
                        </span>
                      )}
                      {clip.game_result && (
                        <span
                          className={`flex items-center gap-1 px-1.5 py-0.5 rounded-full border ${clip.game_result === "victory" ? "bg-green-500/15 border-green-500/25 text-green-300" : clip.game_result === "defeat" ? "bg-red-500/15 border-red-500/25 text-red-300" : "bg-yellow-500/15 border-yellow-500/25 text-yellow-300"}`}
                        >
                          <Trophy size={10} />
                          {clip.game_result}
                        </span>
                      )}
                    </div>
                    <div className="mt-1 flex items-center gap-3">
                      {isReady ? (
                        <span className="flex items-center gap-1 text-xs text-green-400">
                          <CircleCheckBig size={12} /> Ready
                        </span>
                      ) : (
                        <span className="text-xs text-yellow-400">{clip.status}...</span>
                      )}
                      {renderYouTubeStatus(clip)}
                    </div>
                  </div>

                  {/* Actions */}
                  <div className="flex items-center gap-2 shrink-0">
                    {isReady && (
                      <a
                        href={downloadClip(clip.id)}
                        className="p-2 hover:bg-slate-700 rounded-lg text-slate-400 hover:text-green-400 transition-colors"
                        title="Download clip"
                      >
                        <Download size={18} />
                      </a>
                    )}
                    <button
                      onClick={() => setExpandedClipId(isExpanded ? null : clip.id)}
                      className="p-2 hover:bg-slate-700 rounded-lg text-slate-400 hover:text-slate-200 transition-colors"
                      title="Edit YouTube info"
                    >
                      {isExpanded ? <ChevronUp size={18} /> : <ChevronDown size={18} />}
                    </button>
                  </div>
                </div>

                {/* Inline video preview */}
                {isPreviewing && (
                  <div className="border-t border-slate-800 bg-black">
                    {previewLoading ? (
                      <div className="flex items-center justify-center py-12">
                        <LoaderCircle size={24} className="animate-spin text-slate-500" />
                      </div>
                    ) : previewUrl ? (
                      <>
                        <video
                          src={previewUrl}
                          controls
                          autoPlay
                          className="w-full max-h-[480px]"
                          onContextMenu={(e) => e.preventDefault()}
                        />
                        {job?.outro_url && (
                          <div className="flex items-center gap-3 px-4 py-2 bg-slate-900/80 border-t border-slate-800">
                            <button
                              onClick={() => togglePreview(clip, !previewWithOutro)}
                              className={`flex items-center gap-1.5 px-3 py-1 text-xs font-medium rounded-lg transition-colors ${previewWithOutro ? "bg-purple-600 text-white" : "bg-slate-700 text-slate-300 hover:bg-slate-600"}`}
                            >
                              <Film size={12} />
                              {previewWithOutro ? "Showing with outro" : "Preview with outro"}
                            </button>
                            {previewWithOutro && (
                              <span className="text-[11px] text-slate-500">Generated at 640p for speed</span>
                            )}
                          </div>
                        )}
                      </>
                    ) : null}
                  </div>
                )}

                {/* Metadata editor */}
                {isExpanded && (
                  <div className="border-t border-slate-800 p-4 bg-slate-900/50">
                    <ClipMetadataEditor
                      clip={clip}
                      onSave={handleSaveMetadata}
                      onError={(message) => toast.error(message)}
                      saving={savingClipId === clip.id}
                    />
                    {clip.description && (
                      <button
                        onClick={() => handleApplyToAll(clip)}
                        className="flex items-center gap-1.5 mt-3 text-xs text-slate-500 hover:text-purple-400 transition-colors"
                      >
                        <Copy size={14} />
                        Apply this description & tags to all other clips
                      </button>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* thumbnailClip is never set to a clip here; kept to match the original behavior */}
      {thumbnailClip && (
        <ThumbnailGeneratorModal
          clip={thumbnailClip}
          isOpen={!!thumbnailClip}
          onClose={() => setThumbnailClip(null)}
          onSuccess={() => {
            setThumbnailClip(null);
            refetch();
          }}
        />
      )}

      <YouTubeSetupWizard
        isOpen={showSetupWizard}
        onClose={() => setShowSetupWizard(false)}
        onComplete={handleSetupComplete}
      />
    </div>
  );
}

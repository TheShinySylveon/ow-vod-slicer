import { useEffect, useRef, useState } from "react";
import { CircleAlert, X } from "lucide-react";
import { formatTime } from "../../utils/time";
import { generateClipThumbnail, getVideoPresignedUrl } from "../../api/client";

/** Modal that lets the user scrub through a clip and pick a frame as its thumbnail. */
const ThumbnailGeneratorModal = ({ clip, isOpen, onClose, onSuccess }) => {
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [videoUrl, setVideoUrl] = useState(null);

  // Lock page scroll while open and load the clip's video URL
  useEffect(() => {
    if (isOpen && clip?.output_url) {
      document.body.style.overflow = "hidden";
      getVideoPresignedUrl(clip.output_url)
        .then((url) => setVideoUrl(url))
        .catch((err) => {
          console.error("Failed to get video URL:", err);
          setError("Failed to load video");
        });
      if (videoRef.current) videoRef.current.currentTime = 0;
    } else if (isOpen) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "";
    }
    return () => {
      document.body.style.overflow = "";
    };
  }, [isOpen, clip]);

  const handleLoadedMetadata = () => {
    if (videoRef.current) {
      setDuration(videoRef.current.duration);
      setCurrentTime(0);
      drawFrame();
    }
  };

  /** Copy the video's current frame onto the preview canvas. */
  const drawFrame = () => {
    if (videoRef.current && canvasRef.current) {
      const ctx = canvasRef.current.getContext("2d");
      canvasRef.current.width = videoRef.current.videoWidth;
      canvasRef.current.height = videoRef.current.videoHeight;
      ctx.drawImage(videoRef.current, 0, 0);
    }
  };

  const seekTo = (time) => {
    setCurrentTime(time);
    if (videoRef.current) {
      videoRef.current.currentTime = time;
      setTimeout(() => drawFrame(), 100);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      await generateClipThumbnail(clip.id);
      onSuccess();
      onClose();
    } catch (err) {
      setError(err.message || "Failed to generate thumbnail");
      setSaving(false);
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 bg-black/80 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="card w-full max-w-3xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between mb-6 sticky top-0 bg-slate-800 -m-4 p-4 mb-4">
          <h2 className="text-xl font-bold text-slate-100">Generate Thumbnail - Clip {clip.order_index + 1}</h2>
          <button
            onClick={onClose}
            className="p-1 hover:bg-slate-700 rounded transition-colors flex-shrink-0"
            disabled={saving}
          >
            <X className="text-slate-400" size={24} />
          </button>
        </div>

        <div className="space-y-6">
          <div className="space-y-4">
            <div>
              <label className="text-sm font-medium text-slate-300 block mb-2">Video Preview</label>
              {/* The video stays hidden; frames are drawn onto the canvas instead */}
              <video
                ref={videoRef}
                src={videoUrl}
                className="w-full aspect-video rounded-lg bg-black hidden"
                onLoadedMetadata={handleLoadedMetadata}
                onSeeked={() => {
                  drawFrame();
                }}
              />
              <canvas ref={canvasRef} className="w-full rounded-lg bg-black max-w-full" />
            </div>

            <div className="space-y-3">
              <div className="flex justify-between text-sm text-slate-400">
                <span className="font-medium">Frame Scrubber</span>
                <span className="text-slate-300">
                  {formatTime(currentTime)} / {formatTime(duration)}
                </span>
              </div>
              <input
                type="range"
                min="0"
                max={duration || 0}
                step="0.033"
                value={currentTime}
                onChange={(e) => seekTo(parseFloat(e.target.value))}
                onKeyDown={(e) => {
                  const step = duration / 100;
                  if (e.key === "ArrowLeft") {
                    seekTo(Math.max(0, currentTime - step));
                  } else if (e.key === "ArrowRight") {
                    seekTo(Math.min(duration, currentTime + step));
                  }
                }}
                className="w-full h-2 bg-slate-700 rounded-lg appearance-none cursor-pointer"
              />
              <div className="flex gap-2 text-xs text-slate-500">
                <span>Tip: Use arrow keys for frame-by-frame control</span>
              </div>
            </div>
          </div>

          {error && (
            <div className="p-3 bg-red-500/20 border border-red-500/50 rounded-lg text-red-300 text-sm flex gap-2 items-start">
              <CircleAlert size={16} className="flex-shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <div className="flex gap-3 justify-end pt-4 border-t border-slate-700">
            <button onClick={onClose} className="btn-secondary" disabled={saving}>
              Cancel
            </button>
            <button onClick={handleSave} className="btn-primary px-6" disabled={saving}>
              {saving ? (
                <span className="flex items-center gap-2">
                  <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  Saving...
                </span>
              ) : (
                "Use This Frame"
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default ThumbnailGeneratorModal;

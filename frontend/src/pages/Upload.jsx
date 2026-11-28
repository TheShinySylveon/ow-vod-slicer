import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, CircleAlert, CircleCheckBig, Clock, FilePlay, Film, RotateCcw, Upload as UploadIcon } from "lucide-react";
import { useToast } from "../components/Toast";
import StepProgress from "../components/StepProgress";
import HelpTooltip from "../components/HelpTooltip";
import FileDropZone from "../components/upload/FileDropZone";
import OutroCard from "../components/upload/OutroCard";
import BatchUploadSummary from "../components/upload/BatchUploadSummary";
import UploadComplete from "../components/upload/UploadComplete";
import { OUTRO_STORAGE_KEY, estimateUploadTime } from "../components/upload/uploadHelpers";
import { formatBytes } from "../utils/time";
import { batchStartDetection, getGlobalOutro, startDetection, uploadOutro, uploadVOD } from "../api/client";

export default function Upload() {
  const navigate = useNavigate();
  const toast = useToast();

  const [selectedFile, setSelectedFile] = useState(null);
  const [selectedFiles, setSelectedFiles] = useState([]);
  const isBatch = selectedFiles.length > 1;
  const [outroFile, setOutroFile] = useState(null);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [outroProgress, setOutroProgress] = useState(0);
  const [uploading, setUploading] = useState(false);
  // "select" → "uploading" → "uploaded" (batch only) → "done"
  const [stage, setStage] = useState("select");
  const [savedOutro, setSavedOutro] = useState(null);
  const [reuseSavedOutro, setReuseSavedOutro] = useState(false);
  const [defaultOutro, setDefaultOutro] = useState(null);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [uploadedJobIds, setUploadedJobIds] = useState([]);
  const [fileStatuses, setFileStatuses] = useState([]);

  // Load the last-used outro from localStorage and the global default outro.
  useEffect(() => {
    const stored = localStorage.getItem(OUTRO_STORAGE_KEY);
    if (stored) {
      try {
        setSavedOutro(JSON.parse(stored));
      } catch {
        // ignore malformed value
      }
    }
    getGlobalOutro()
      .then((res) => {
        if (res.data.configured) setDefaultOutro(res.data);
      })
      .catch(() => {});
  }, []);

  const handleFilesSelected = (files) => {
    setSelectedFiles(files);
    if (files.length === 1) setSelectedFile(files[0]);
    else setSelectedFile(null);
    setFileStatuses(files.map((f) => ({ name: f.name, status: "pending" })));
    setUploadedJobIds([]);
  };

  const handleFileSelected = (file) => {
    setSelectedFile(file);
    setSelectedFiles([file]);
    setFileStatuses([{ name: file.name, status: "pending" }]);
    setUploadedJobIds([]);
  };

  /** Uploads a newly chosen outro (and remembers it), or returns the reused one's URL. */
  const resolveOutroUrl = async () => {
    let outroUrl = null;
    if (outroFile) {
      toast.info("Uploading outro...");
      outroUrl = (await uploadOutro(outroFile, setOutroProgress)).data.outro_url;
      localStorage.setItem(
        OUTRO_STORAGE_KEY,
        JSON.stringify({
          name: outroFile.name,
          url: outroUrl,
          date: new Date().toISOString(),
        }),
      );
    } else if (reuseSavedOutro && savedOutro?.url) {
      outroUrl = savedOutro.url;
    }
    return outroUrl;
  };

  const handleUpload = async () => {
    const files = selectedFiles.length > 0 ? selectedFiles : selectedFile ? [selectedFile] : [];
    if (files.length === 0) return;

    setUploading(true);
    setStage("uploading");
    try {
      const outroUrl = await resolveOutroUrl();

      if (files.length === 1) {
        toast.info("Uploading your VOD...");
        const jobId = (await uploadVOD(files[0], setUploadProgress)).data.job_id;
        toast.success("Upload complete! Starting game detection...");
        await startDetection(jobId, outroUrl);
        setStage("done");
        setTimeout(() => navigate(`/jobs/${jobId}`), 1500);
      } else {
        // Batch: upload sequentially, tracking per-file status. Detection is
        // started separately from the "uploaded" summary screen.
        const jobIds = [];
        const statuses = files.map((f) => ({ name: f.name, status: "pending" }));
        setFileStatuses([...statuses]);

        for (let i = 0; i < files.length; i++) {
          setCurrentIndex(i);
          statuses[i] = { ...statuses[i], status: "uploading" };
          setFileStatuses([...statuses]);
          setUploadProgress(0);
          try {
            toast.info(`Uploading ${i + 1}/${files.length}: ${files[i].name}`);
            const jobId = (await uploadVOD(files[i], setUploadProgress)).data.job_id;
            jobIds.push(jobId);
            statuses[i] = { ...statuses[i], status: "done", jobId };
            setFileStatuses([...statuses]);
            setUploadedJobIds([...jobIds]);
          } catch (err) {
            statuses[i] = { ...statuses[i], status: "error", error: err.message };
            setFileStatuses([...statuses]);
            toast.error(`Failed to upload ${files[i].name}: ${err.message}`);
          }
        }

        if (jobIds.length > 0) {
          setStage("uploaded");
          toast.success(`${jobIds.length}/${files.length} VODs uploaded successfully.`);
        } else {
          toast.error("All uploads failed.");
          setStage("select");
        }
      }
    } catch (err) {
      toast.error(`Upload failed: ${err.message}`);
      setStage("select");
    } finally {
      setUploading(false);
    }
  };

  const handleStartBatchDetection = async () => {
    if (uploadedJobIds.length === 0) return;
    setUploading(true);
    try {
      toast.info("Starting detection on all uploaded VODs...");
      await batchStartDetection(uploadedJobIds);
      toast.success("Detection started on all VODs!");
      setStage("done");
      setTimeout(() => navigate("/"), 1500);
    } catch (err) {
      toast.error(`Failed to start batch detection: ${err.message}`);
    } finally {
      setUploading(false);
    }
  };

  const resetSelection = () => {
    setSelectedFile(null);
    setSelectedFiles([]);
    setFileStatuses([]);
    setUploadedJobIds([]);
    setCurrentIndex(0);
    setUploadProgress(0);
    setStage("select");
  };

  const hasFiles = selectedFiles.length > 0 || !!selectedFile;

  return (
    <div className="max-w-3xl mx-auto px-4 py-8">
      <StepProgress currentStep={0} />

      <div className="mt-8 mb-8">
        <h2 className="text-2xl font-bold text-slate-100">
          Upload Your VOD{selectedFiles.length > 1 ? "s" : ""}
        </h2>
        <p className="text-sm text-slate-500 mt-1">
          Drop in your stream recording{selectedFiles.length > 1 ? "s" : ""} and we'll find each game automatically.
        </p>
      </div>

      {stage === "done" ? (
        <UploadComplete isBatch={isBatch} />
      ) : stage === "uploaded" ? (
        <BatchUploadSummary
          fileStatuses={fileStatuses}
          uploadedJobIds={uploadedJobIds}
          busy={uploading}
          onStartDetection={handleStartBatchDetection}
          onReset={resetSelection}
        />
      ) : (
        <div className="space-y-5">
          <div className="bg-slate-900/70 border border-slate-800/60 rounded-xl p-6">
            <div className="flex items-center gap-2 mb-4">
              <Film size={20} className="text-purple-400" />
              <h3 className="text-base font-semibold text-slate-200">
                Stream Recording{selectedFiles.length > 1 ? "s" : ""}
              </h3>
              <HelpTooltip text="Your full stream recordings. You can select multiple files to process them as a batch. Supports MP4, MKV, MOV, and other common formats up to 50 GB each." />
            </div>

            {hasFiles && !uploading ? (
              // Files picked, not uploading yet: list them with size + time estimate.
              <div className="space-y-2">
                {(selectedFiles.length > 0 ? selectedFiles : [selectedFile]).map((file, index) => (
                  <div key={index} className="flex items-center justify-between bg-slate-800/70 rounded-lg p-3">
                    <div className="flex items-center gap-3 flex-1 min-w-0">
                      <FilePlay size={16} className="text-purple-400 flex-shrink-0" />
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-slate-200 truncate">{file.name}</p>
                        <p className="text-xs text-slate-500">
                          {formatBytes(file.size)}
                          <span className="text-slate-600 ml-2 inline-flex items-center gap-1">
                            <Clock size={10} /> {estimateUploadTime(file.size)}
                          </span>
                        </p>
                      </div>
                    </div>
                  </div>
                ))}
                <button
                  onClick={resetSelection}
                  className="flex items-center gap-1 text-sm text-slate-400 hover:text-slate-200 transition-colors mt-1"
                >
                  <RotateCcw size={14} /> Change
                </button>
              </div>
            ) : hasFiles && uploading ? (
              // Uploading: per-file status (batch) and overall progress bar.
              <div className="space-y-3">
                {isBatch && (
                  <div className="space-y-2">
                    {fileStatuses.map((file, index) => (
                      <div key={index} className="flex items-center gap-3 py-2 px-3 rounded-lg bg-slate-800/40">
                        <FilePlay
                          size={14}
                          className={
                            file.status === "done"
                              ? "text-green-400"
                              : file.status === "uploading"
                                ? "text-purple-400"
                                : file.status === "error"
                                  ? "text-red-400"
                                  : "text-slate-600"
                          }
                        />
                        <span
                          className={`text-sm flex-1 truncate ${file.status === "uploading" ? "text-slate-200" : "text-slate-400"}`}
                        >
                          {file.name}
                        </span>
                        {file.status === "done" && <CircleCheckBig size={14} className="text-green-400" />}
                        {file.status === "error" && <CircleAlert size={14} className="text-red-400" />}
                        {file.status === "uploading" && (
                          <span className="text-xs text-purple-400 font-mono">{uploadProgress}%</span>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                <div>
                  <div className="flex justify-between text-xs text-slate-400 mb-1.5">
                    <span>
                      {isBatch
                        ? `Uploading ${currentIndex + 1}/${selectedFiles.length}: ${selectedFiles[currentIndex]?.name}`
                        : "Uploading VOD..."}
                    </span>
                    <span className="font-mono">{uploadProgress}%</span>
                  </div>
                  <div className="h-2.5 bg-slate-800 rounded-full overflow-hidden">
                    <div
                      className="h-full bg-gradient-to-r from-purple-600 to-purple-400 rounded-full transition-all duration-300"
                      style={{ width: `${uploadProgress}%` }}
                    />
                  </div>
                </div>
              </div>
            ) : (
              <FileDropZone
                accept="video/*"
                label="Drop your VODs here"
                sublabel="or click to browse -- select multiple files for batch processing"
                onFile={handleFileSelected}
                onFiles={handleFilesSelected}
                multiple
              />
            )}
          </div>

          <OutroCard
            outroFile={outroFile}
            onOutroFileChange={setOutroFile}
            savedOutro={savedOutro}
            reuseSavedOutro={reuseSavedOutro}
            onReuseSavedOutroChange={setReuseSavedOutro}
            defaultOutro={defaultOutro}
            uploading={uploading}
            outroProgress={outroProgress}
          />

          <button
            onClick={handleUpload}
            disabled={!hasFiles || uploading}
            className="w-full flex items-center justify-center gap-2.5 py-3.5 bg-purple-600 hover:bg-purple-500 disabled:bg-slate-800
              text-white disabled:text-slate-500 font-semibold rounded-xl transition-all duration-150 disabled:cursor-not-allowed
              shadow-lg shadow-purple-500/10 hover:shadow-purple-500/25 disabled:shadow-none"
          >
            {uploading ? (
              <>
                <div className="w-5 h-5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                {isBatch ? `Uploading ${currentIndex + 1}/${selectedFiles.length}...` : "Uploading..."}
              </>
            ) : (
              <>
                <UploadIcon size={20} />
                {selectedFiles.length > 1 ? `Upload ${selectedFiles.length} VODs & Detect Games` : "Upload & Detect Games"}
                <ArrowRight size={18} />
              </>
            )}
          </button>
        </div>
      )}
    </div>
  );
}

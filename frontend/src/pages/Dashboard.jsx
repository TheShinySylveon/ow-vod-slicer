import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Film, Plus, RefreshCw } from "lucide-react";
import { useToast } from "../components/Toast";
import { ConfirmDialog, EmptyState, TableSkeleton } from "../components/ui";
import BatchActionBar from "../components/dashboard/BatchActionBar";
import YouTubeUploadProgress from "../components/dashboard/YouTubeUploadProgress";
import JobRow from "../components/dashboard/JobRow";
import {
  batchGetYouTubeUploadStatus,
  batchStartProcessing,
  batchUploadToYouTube,
  deleteJob,
  getAllJobs,
  getYouTubePrivacy,
  getYouTubeStatus,
} from "../api/client";

const PAGE_SIZE = 50;

/** A jobs page may come back as a bare array or as `{ jobs: [...] }`. */
const jobsOfPage = (page) => (Array.isArray(page) ? page : page?.jobs || []);

const isUploadable = (job) => job.status === "done" && job.clips?.length > 0;

export default function Dashboard() {
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [jobToDelete, setJobToDelete] = useState(null);
  const [selectedIds, setSelectedIds] = useState(new Set());
  const [batchMode, setBatchMode] = useState("process"); // "process" | "upload"
  const [youtubeConnected, setYoutubeConnected] = useState(false);
  const [youtubePrivacy, setYoutubePrivacy] = useState("unlisted");
  const [ytUploading, setYtUploading] = useState(false);
  const [ytUploadJobIds, setYtUploadJobIds] = useState([]);
  const [ytUploadStatus, setYtUploadStatus] = useState(null);

  // Load YouTube connection status and default privacy once.
  useEffect(() => {
    (async () => {
      try {
        const [statusResult, privacyResult] = await Promise.allSettled([getYouTubeStatus(), getYouTubePrivacy()]);
        if (statusResult.status === "fulfilled") setYoutubeConnected(statusResult.value.data.connected);
        if (privacyResult.status === "fulfilled") setYoutubePrivacy(privacyResult.value.data.privacy || "unlisted");
      } catch {
        // ignore
      }
    })();
  }, []);

  // Poll batch YouTube upload status while an upload is running.
  useEffect(() => {
    if (!ytUploading || ytUploadJobIds.length === 0) return;
    const interval = setInterval(async () => {
      try {
        const res = await batchGetYouTubeUploadStatus(ytUploadJobIds);
        setYtUploadStatus(res.data);
        if (res.data.all_done) {
          setYtUploading(false);
          setYtUploadJobIds([]);
          queryClient.invalidateQueries({ queryKey: ["jobs"] });
          toast.success("YouTube upload complete!");
        }
      } catch {
        // ignore
      }
    }, 3000);
    return () => clearInterval(interval);
  }, [ytUploading, ytUploadJobIds, queryClient, toast]);

  const {
    data,
    isLoading,
    isError,
    isFetching,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
  } = useInfiniteQuery({
    queryKey: ["jobs"],
    queryFn: async ({ pageParam = 0 }) => (await getAllJobs(pageParam, PAGE_SIZE)).data,
    getNextPageParam: (lastPage, allPages) => {
      if (jobsOfPage(lastPage).length >= PAGE_SIZE) {
        return allPages.reduce((total, page) => total + jobsOfPage(page).length, 0);
      }
    },
    // Keep refreshing every 10s while any job on the first page is still in progress.
    refetchInterval: (query) => {
      const pages = query.state.data?.pages;
      if (!pages || pages.length === 0) return false;
      return jobsOfPage(pages[0]).some((job) => !["done", "error"].includes(job.status)) ? 10000 : false;
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (jobId) => deleteJob(jobId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      toast.success("Job deleted");
      setJobToDelete(null);
    },
    onError: (err) => {
      toast.error(`Failed to delete: ${err.message}`);
      setJobToDelete(null);
    },
  });

  const batchProcessMutation = useMutation({
    mutationFn: (jobIds) => batchStartProcessing(jobIds),
    onSuccess: (res) => {
      const result = res.data;
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      setSelectedIds(new Set());
      if (result.started > 0) {
        toast.success(`Processing started on ${result.started} job${result.started > 1 ? "s" : ""}`);
      }
      if (result.skipped > 0) {
        toast.info(`${result.skipped} job${result.skipped > 1 ? "s" : ""} skipped (not in review status)`);
      }
    },
    onError: (err) => {
      toast.error(`Batch processing failed: ${err.message}`);
    },
  });

  const batchYouTubeMutation = useMutation({
    mutationFn: (jobIds) => batchUploadToYouTube(jobIds, youtubePrivacy),
    onSuccess: (res) => {
      const result = res.data;
      const jobIds = Array.from(selectedIds);
      setSelectedIds(new Set());
      if (result.started > 0) {
        setYtUploading(true);
        setYtUploadJobIds(jobIds);
        setYtUploadStatus(null);
        toast.info(`Uploading ${result.started} job${result.started > 1 ? "s" : ""} to YouTube...`);
      }
      if (result.skipped > 0) {
        toast.info(`${result.skipped} job${result.skipped > 1 ? "s" : ""} skipped (no ready clips)`);
      }
    },
    onError: (err) => {
      toast.error(`YouTube upload failed: ${err.message}`);
    },
  });

  // "N" shortcut opens the upload page (unless typing in a field).
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (
        e.key === "n" &&
        !e.ctrlKey &&
        !e.metaKey &&
        e.target.tagName !== "INPUT" &&
        e.target.tagName !== "TEXTAREA"
      ) {
        navigate("/upload");
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [navigate]);

  const jobs = (data?.pages || []).flatMap(jobsOfPage);
  const reviewJobs = jobs.filter((job) => job.status === "review");
  const canBatchProcess = reviewJobs.length > 1;
  const uploadableJobs = jobs.filter(isUploadable);
  const canBatchUpload = uploadableJobs.length > 0 && youtubeConnected;
  const selectableJobs = batchMode === "upload" ? uploadableJobs : reviewJobs;
  const showCheckboxes = batchMode === "upload" ? canBatchUpload : canBatchProcess;

  const toggleSelected = (jobId) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(jobId)) next.delete(jobId);
      else next.add(jobId);
      return next;
    });
  };

  const toggleSelectAll = () => {
    if (selectedIds.size === selectableJobs.length) setSelectedIds(new Set());
    else setSelectedIds(new Set(selectableJobs.map((job) => job.id)));
  };

  const changeBatchMode = (mode) => {
    setBatchMode(mode);
    setSelectedIds(new Set());
  };

  const isSelectable = (job) => (batchMode === "upload" ? isUploadable(job) : job.status === "review");

  const jobLink = (job) => (job.status === "done" ? `/jobs/${job.id}/clips` : `/jobs/${job.id}`);

  return (
    <div className="max-w-5xl mx-auto px-4 py-8">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h2 className="text-2xl font-bold text-slate-100">Your VODs</h2>
          <p className="text-sm text-slate-500 mt-1">
            {jobs.length > 0 ? `${jobs.length} VOD${jobs.length === 1 ? "" : "s"}` : "No uploads yet"}
            {isFetching && !isLoading && (
              <span className="ml-2 inline-flex items-center gap-1 text-slate-600">
                <RefreshCw size={11} className="animate-spin" />
              </span>
            )}
          </p>
        </div>
        <Link
          to="/upload"
          className="flex items-center gap-2 px-5 py-2.5 bg-purple-600 hover:bg-purple-500 text-white text-sm font-medium rounded-lg transition-all shadow-lg shadow-purple-500/10 hover:shadow-purple-500/25"
        >
          <Plus size={18} />
          New VOD
          <kbd className="hidden sm:inline-block ml-1 px-1.5 py-0.5 bg-purple-700/60 rounded text-[10px] text-purple-200">
            N
          </kbd>
        </Link>
      </div>

      {(canBatchProcess || canBatchUpload) && (
        <BatchActionBar
          batchMode={batchMode}
          canBatchProcess={canBatchProcess}
          canBatchUpload={canBatchUpload}
          onChangeMode={changeBatchMode}
          selectedIds={selectedIds}
          selectableCount={selectableJobs.length}
          onToggleSelectAll={toggleSelectAll}
          onProcess={() => batchProcessMutation.mutate(Array.from(selectedIds))}
          isProcessing={batchProcessMutation.isPending}
          onUpload={() => batchYouTubeMutation.mutate(Array.from(selectedIds))}
          isUploading={batchYouTubeMutation.isPending || ytUploading}
        />
      )}

      {ytUploading && ytUploadStatus && <YouTubeUploadProgress status={ytUploadStatus} />}

      {isLoading ? (
        <TableSkeleton rows={4} />
      ) : isError ? (
        <EmptyState
          icon={RefreshCw}
          title="Couldn't reach the server"
          description="It might still be starting up. Give it a moment and try again."
          action={
            <button
              onClick={() => queryClient.invalidateQueries({ queryKey: ["jobs"] })}
              className="flex items-center gap-2 px-5 py-2.5 bg-purple-600 hover:bg-purple-500 text-white text-sm font-medium rounded-lg transition-colors"
            >
              <RefreshCw size={16} /> Try again
            </button>
          }
        />
      ) : jobs.length === 0 ? (
        <EmptyState
          icon={Film}
          title="No VODs yet"
          description="Upload an Overwatch stream recording and we'll automatically find each game and clip it out for YouTube."
          action={
            <Link
              to="/upload"
              className="flex items-center gap-2 px-5 py-2.5 bg-purple-600 hover:bg-purple-500 text-white text-sm font-medium rounded-lg transition-colors"
            >
              <Plus size={18} /> Upload Your First VOD
            </Link>
          }
        />
      ) : (
        <div className="space-y-2">
          {jobs.map((job) => (
            <JobRow
              key={job.id}
              job={job}
              onOpen={() => navigate(jobLink(job))}
              showCheckbox={showCheckboxes && isSelectable(job)}
              selected={selectedIds.has(job.id)}
              batchMode={batchMode}
              onToggleSelected={() => toggleSelected(job.id)}
              onDelete={() => setJobToDelete(job)}
            />
          ))}
          {hasNextPage && (
            <button
              onClick={() => fetchNextPage()}
              disabled={isFetchingNextPage}
              className="w-full py-3 mt-2 bg-slate-900/50 hover:bg-slate-800/60 border border-slate-800/60 rounded-xl text-sm text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2 disabled:opacity-50"
            >
              {isFetchingNextPage ? (
                <>
                  <RefreshCw size={14} className="animate-spin" />
                  Loading...
                </>
              ) : (
                <>
                  <ChevronDown size={14} />
                  Load More
                </>
              )}
            </button>
          )}
        </div>
      )}

      <ConfirmDialog
        open={!!jobToDelete}
        title="Delete this VOD?"
        message={`This will permanently delete "${jobToDelete?.vod_filename}" and all its clips. This can't be undone.`}
        confirmLabel="Delete"
        variant="danger"
        onConfirm={() => deleteMutation.mutate(jobToDelete.id)}
        onCancel={() => setJobToDelete(null)}
      />
    </div>
  );
}

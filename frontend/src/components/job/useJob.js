import { useQuery } from "@tanstack/react-query";
import { getJob } from "../../api/client";

/**
 * Fetches a job and keeps polling it until it reaches a terminal state.
 * Polls every 5s while detecting, every 2s otherwise; stops on done/error.
 */
export default function useJob(jobId, enabled = true) {
  return useQuery({
    queryKey: ["job", jobId],
    queryFn: () => getJob(jobId).then((res) => res.data),
    enabled,
    refetchInterval: (query) => {
      const job = query.state.data;
      return job && ["done", "error"].includes(job.status)
        ? false
        : job?.status === "detecting"
          ? 5000
          : 2000;
    },
  });
}

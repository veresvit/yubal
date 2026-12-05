import type { CreateJobRequest } from "@/api/jobs";
import {
  RecordingFields,
  type RecordingOptions,
} from "@/components/common/recording-fields";
import { UrlInput } from "@/components/common/url-input";
import { LogsPanel } from "@/features/logs/logs-panel";
import { JobsPanel } from "@/features/jobs/jobs-panel";
import { useJobs } from "@/features/jobs/jobs-context";
import { isValidUrl } from "@/lib/url";
import { Button, InputGroup, NumberField } from "@heroui/react";
import { DownloadIcon, HashIcon } from "lucide-react";
import { memo, useState } from "react";

const DEFAULT_MAX_ITEMS = 100;
const DEFAULT_RECORDING_OPTIONS = {
  recording_selection: "canonical",
  album_edition: null,
} satisfies RecordingOptions;

interface DownloadFormProps {
  onDownload: (request: CreateJobRequest) => Promise<boolean>;
}

const DownloadForm = memo(function DownloadForm({
  onDownload,
}: DownloadFormProps) {
  const [url, setUrl] = useState("");
  const [maxItems, setMaxItems] = useState(DEFAULT_MAX_ITEMS);
  const [recordingOptions, setRecordingOptions] = useState<RecordingOptions>(
    DEFAULT_RECORDING_OPTIONS,
  );
  const [isSubmitting, setIsSubmitting] = useState(false);

  const canDownload = isValidUrl(url);

  const handleDownload = async () => {
    if (!canDownload) return;
    setIsSubmitting(true);
    try {
      if (await onDownload({ url, max_items: maxItems, ...recordingOptions })) {
        setUrl("");
        setRecordingOptions(DEFAULT_RECORDING_OPTIONS);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <section className="mb-8 flex flex-col gap-3">
      <div className="flex gap-2">
        <div className="min-w-0 flex-1">
          <UrlInput
            value={url}
            onChange={setUrl}
            disabled={isSubmitting}
            placeholder="Track, album, or playlist URL"
          />
        </div>
        <NumberField
          className="w-24"
          aria-label="Max number of tracks to download"
          value={maxItems}
          onChange={(value) => {
            if (!Number.isNaN(value) && value >= 1) setMaxItems(value);
          }}
          minValue={1}
          maxValue={10000}
          isDisabled={isSubmitting}
        >
          <InputGroup>
            <InputGroup.Prefix>
              <HashIcon className="text-muted h-4 w-4" />
            </InputGroup.Prefix>
            <InputGroup.Input
              placeholder="Max"
              className="w-full min-w-0 font-mono"
            />
          </InputGroup>
        </NumberField>
        <Button
          variant="primary"
          className="shrink-0"
          onPress={handleDownload}
          isDisabled={!canDownload}
          isPending={isSubmitting}
        >
          <DownloadIcon className="h-4 w-4" />
          Download
        </Button>
      </div>
      <RecordingFields
        value={recordingOptions}
        onChange={setRecordingOptions}
        isDisabled={isSubmitting}
      />
    </section>
  );
});

export function JobsPage() {
  const { jobs, isLoading, startJob, cancelJob, deleteJob } = useJobs();

  const handleDeleteJob = async (jobId: string) => {
    await deleteJob(jobId);
  };

  return (
    <>
      {/* Page Title */}
      <h1 className="text-foreground mb-6 text-2xl font-bold">Downloads</h1>

      {/* URL Input Section */}
      <DownloadForm onDownload={startJob} />

      {/* Downloads Panels */}
      <section className="flex flex-col gap-6">
        <JobsPanel
          jobs={jobs}
          isLoading={isLoading}
          onCancel={cancelJob}
          onDelete={handleDeleteJob}
        />
        <LogsPanel jobs={jobs} />
      </section>
    </>
  );
}

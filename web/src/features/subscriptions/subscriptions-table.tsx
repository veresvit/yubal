import type { Subscription, SubscriptionUpdate } from "@/api/subscriptions";
import {
  RecordingFields,
  type RecordingOptions,
} from "@/components/common/recording-fields";
import { useTimeAgo } from "@/hooks/use-time-ago";
import {
  Button,
  EmptyState,
  Modal,
  Spinner,
  Switch,
  Table,
} from "@heroui/react";
import {
  InboxIcon,
  ListMusicIcon,
  PencilIcon,
  RefreshCwIcon,
  Trash2Icon,
} from "lucide-react";
import { useCallback, useState } from "react";

type ColumnKey = "name" | "lastSynced" | "limit" | "enabled" | "actions";

function TimeAgo({ dateString }: { dateString: string | null | undefined }) {
  return useTimeAgo(dateString);
}

const columns: { name: string; id: ColumnKey }[] = [
  { name: "Playlist", id: "name" },
  { name: "Last synced", id: "lastSynced" },
  { name: "Limit", id: "limit" },
  { name: "Enabled", id: "enabled" },
  { name: "Actions", id: "actions" },
];

type SubscriptionsTableProps = {
  subscriptions: Subscription[];
  isLoading?: boolean;
  isSchedulerEnabled?: boolean;
  onToggleEnabled: (id: string, enabled: boolean) => void;
  onUpdateSettings: (
    id: string,
    updates: SubscriptionUpdate,
  ) => Promise<boolean>;
  onSync: (id: string) => void;
  onDelete: (id: string) => void;
};

function EditRecordingSettings({
  subscription,
  onUpdateSettings,
}: {
  subscription: Subscription;
  onUpdateSettings: SubscriptionsTableProps["onUpdateSettings"];
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [options, setOptions] = useState<RecordingOptions>({
    recording_selection: subscription.recording_selection,
    album_edition: subscription.album_edition,
  });

  const handleOpenChange = (open: boolean) => {
    if (open) {
      setOptions({
        recording_selection: subscription.recording_selection,
        album_edition: subscription.album_edition,
      });
    }
    setIsOpen(open);
  };

  const handleSave = async () => {
    setIsSaving(true);
    try {
      if (await onUpdateSettings(subscription.id, options)) setIsOpen(false);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onOpenChange={handleOpenChange}>
      <Button
        variant="ghost"
        size="sm"
        isIconOnly
        aria-label="Edit recording settings"
        className="icon-action"
      >
        <PencilIcon className="size-4" />
      </Button>
      <Modal.Backdrop
        isDismissable={!isSaving}
        isKeyboardDismissDisabled={isSaving}
      >
        <Modal.Container size="lg">
          <Modal.Dialog>
            <Modal.Header>
              <Modal.Heading>Recording settings</Modal.Heading>
            </Modal.Header>
            <Modal.Body>
              <p className="text-muted mb-3 text-sm break-words">
                {subscription.name}
              </p>
              <RecordingFields
                value={options}
                onChange={setOptions}
                isDisabled={isSaving}
              />
            </Modal.Body>
            <Modal.Footer>
              <Button variant="ghost" slot="close" isDisabled={isSaving}>
                Cancel
              </Button>
              <Button
                variant="primary"
                isPending={isSaving}
                onPress={handleSave}
              >
                Save
              </Button>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </Modal>
  );
}

export function SubscriptionsTable({
  subscriptions,
  isLoading,
  isSchedulerEnabled,
  onToggleEnabled,
  onUpdateSettings,
  onSync,
  onDelete,
}: SubscriptionsTableProps) {
  const renderCell = useCallback(
    (
      subscription: Subscription,
      isSchedulerEnabled: boolean,
      columnKey: ColumnKey,
    ) => {
      switch (columnKey) {
        case "name":
          return (
            <div className="flex items-center gap-3">
              {subscription.thumbnail_url ? (
                <img
                  alt=""
                  src={subscription.thumbnail_url}
                  className="size-10 shrink-0 rounded-md object-cover max-md:hidden"
                />
              ) : (
                <div className="bg-surface-tertiary flex size-10 shrink-0 items-center justify-center rounded-md max-md:hidden">
                  <ListMusicIcon className="text-muted size-5" />
                </div>
              )}
              <div>
                {subscription.name}
                <p className="text-muted text-xs">
                  {subscription.recording_selection === "source"
                    ? "Exact source"
                    : "Official recording preferred"}
                  {subscription.album_edition &&
                    ` · ${subscription.album_edition}`}
                </p>
              </div>
            </div>
          );
        case "lastSynced":
          return <TimeAgo dateString={subscription.last_synced_at} />;
        case "limit":
          return subscription.max_items ?? "∞";
        case "enabled":
          return (
            <Switch
              size="sm"
              isDisabled={!isSchedulerEnabled}
              isSelected={subscription.enabled}
              onChange={(enabled) => onToggleEnabled(subscription.id, enabled)}
              aria-label="Toggle auto-sync"
            >
              <Switch.Content>
                <Switch.Control>
                  <Switch.Thumb />
                </Switch.Control>
              </Switch.Content>
            </Switch>
          );
        case "actions":
          return (
            <div className="flex items-center gap-1">
              <EditRecordingSettings
                subscription={subscription}
                onUpdateSettings={onUpdateSettings}
              />
              <Button
                variant="ghost"
                size="sm"
                isIconOnly
                aria-label="Sync now"
                className="icon-action"
                onPress={() => onSync(subscription.id)}
              >
                <RefreshCwIcon className="size-4" />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                isIconOnly
                aria-label="Delete playlist"
                className="icon-action hover:text-danger"
                onPress={() => onDelete(subscription.id)}
              >
                <Trash2Icon className="size-4" />
              </Button>
            </div>
          );
      }
    },
    [onToggleEnabled, onUpdateSettings, onSync, onDelete],
  );

  return (
    <Table>
      <Table.ScrollContainer>
        <Table.Content aria-label="Subscribed playlists">
          <Table.Header columns={columns}>
            {(column) => (
              <Table.Column id={column.id} isRowHeader={column.id === "name"}>
                {column.name}
              </Table.Column>
            )}
          </Table.Header>
          <Table.Body
            items={isLoading ? [] : subscriptions}
            renderEmptyState={() =>
              isLoading ? (
                <EmptyState className="flex min-h-[160px] w-full flex-col items-center justify-center gap-4 text-center">
                  <Spinner size="sm" />
                  <span className="text-muted text-sm">Loading...</span>
                </EmptyState>
              ) : (
                <EmptyState className="flex min-h-[160px] w-full flex-col items-center justify-center gap-4 text-center">
                  <InboxIcon className="text-muted size-6" />
                  <span className="text-muted text-sm">
                    No playlists registered
                  </span>
                </EmptyState>
              )
            }
          >
            {(subscription) => (
              <Table.Row id={subscription.id}>
                {columns.map((column) => (
                  <Table.Cell key={column.id}>
                    {renderCell(subscription, !!isSchedulerEnabled, column.id)}
                  </Table.Cell>
                ))}
              </Table.Row>
            )}
          </Table.Body>
        </Table.Content>
      </Table.ScrollContainer>
    </Table>
  );
}

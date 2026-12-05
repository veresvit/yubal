import type { components } from "@/api/schema";
import {
  Description,
  Input,
  Label,
  ListBox,
  Select,
  TextField,
} from "@heroui/react";

export type RecordingOptions = {
  recording_selection: components["schemas"]["RecordingSelection"];
  album_edition: string | null;
};

type Props = {
  value: RecordingOptions;
  onChange: (value: RecordingOptions) => void;
  isDisabled?: boolean;
};

export function RecordingFields({ value, onChange, isDisabled }: Props) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Select
        fullWidth
        isDisabled={isDisabled}
        value={value.recording_selection}
        onChange={(recording_selection) => {
          if (
            recording_selection === "canonical" ||
            recording_selection === "source"
          ) {
            onChange({ ...value, recording_selection });
          }
        }}
      >
        <Label>Recording selection</Label>
        <Select.Trigger>
          <Select.Value />
          <Select.Indicator />
        </Select.Trigger>
        <Description>
          Exact source uses each submitted video and fails if it is unavailable.
        </Description>
        <Select.Popover>
          <ListBox>
            <ListBox.Item
              id="canonical"
              textValue="Prefer official album recording"
            >
              Prefer official album recording
              <ListBox.ItemIndicator />
            </ListBox.Item>
            <ListBox.Item id="source" textValue="Use exact source recording">
              Use exact source recording
              <ListBox.ItemIndicator />
            </ListBox.Item>
          </ListBox>
        </Select.Popover>
      </Select>
      <TextField
        fullWidth
        isDisabled={isDisabled}
        value={value.album_edition ?? ""}
        onChange={(albumEdition) =>
          onChange({ ...value, album_edition: albumEdition || null })
        }
      >
        <Label>Album edition (optional)</Label>
        <Input placeholder="e.g. Clean" maxLength={80} />
        <Description>
          Adds a label to the album folder and tags. Exact source defaults to
          Source.
        </Description>
      </TextField>
    </div>
  );
}

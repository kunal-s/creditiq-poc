// Test ids: section-files, upload-zone and upload-input (UploadZone), attachments, remove-file.
import { Paperclip, X } from "lucide-react";
import { Panel } from "@/components/common/Panel";
import { UploadZone } from "@/components/documents/UploadZone";
import { t } from "@/config/terminology";
import { formatBytes } from "@/domain/documents";

/** The files received with the application, kept in the browser until the case is created and
 * then uploaded to it, as on the business banking screen. At least one is needed. */
export function LapFilesPanel({
  files,
  onAdd,
  onRemove,
}: {
  files: File[];
  onAdd: (files: File[]) => void;
  onRemove: (index: number) => void;
}) {
  return (
    <Panel
      title={t("lap.section.files.title")}
      subtitle={t("lap.section.files.help")}
      testId="section-files"
    >
      <div className="space-y-3 px-4 py-3">
        <UploadZone compact onFiles={onAdd} />
        {files.length === 0 ? (
          <p className="text-[12px] text-muted-foreground">{t("lap.files.none")}</p>
        ) : (
          <div>
            <p className="field-label">{t("lap.files.attached", { n: files.length })}</p>
            <ul className="mt-1 divide-y divide-border/70 text-[12.5px]" data-testid="attachments">
              {files.map((f, i) => (
                <li key={`${f.name}-${i}`} className="flex items-center gap-2 py-1.5">
                  <Paperclip className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
                  <span className="min-w-0 flex-1 break-all">{f.name}</span>
                  <span className="shrink-0 tabular text-[11px] text-muted-foreground">
                    {formatBytes(f.size)}
                  </span>
                  <button
                    type="button"
                    aria-label={t("action.remove")}
                    data-testid="remove-file"
                    onClick={() => onRemove(i)}
                    className="rounded p-0.5 text-muted-foreground hover:bg-muted"
                  >
                    <X className="size-3.5" aria-hidden />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Panel>
  );
}

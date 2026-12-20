"use client";

import { useState } from "react";
import { apiFetch, errorMessage } from "../../lib/api";
import { useApi } from "../../lib/hooks/useApi";
import type { DocumentRow, DocumentStatus } from "../../lib/types";
import { Button } from "../ui/Button";
import { Alert, ErrorState, SkeletonText } from "../ui/Feedback";
import { Modal } from "../ui/Modal";

interface CurriculumTopic {
  id: string;
  topic: string;
  unit: number | null;
  source_page_number: number | null;
  review_status: string;
  subtopics: { id: string; name: string }[];
  learning_objectives: { id: string; statement: string }[];
}

type Decision = "approve" | "reject";

export function CurriculumReviewDialog({ document, onClose, onReviewed }: {
  document: DocumentRow;
  onClose: () => void;
  onReviewed: (status: DocumentStatus) => void;
}) {
  const path = `/documents/${document.id}/curriculum`;
  const review = useApi<{ curriculum: CurriculumTopic[] }>(path);
  const [checked, setChecked] = useState<string[]>([]);
  const [saving, setSaving] = useState<Decision | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pending = review.data?.curriculum.filter((topic) => topic.review_status === "pending_review") ?? [];
  const selected = pending.filter((topic) => checked.includes(topic.id)).map((topic) => topic.id);

  async function submit(decision: Decision) {
    if (saving || review.loading || !selected.length) return;
    setSaving(decision);
    setError(null);
    try {
      const result = await apiFetch<{ document_status: DocumentStatus }>(`${path}/${decision}`, {
        method: "POST",
        body: { topic_ids: selected },
      });
      setChecked([]);
      onReviewed(result.document_status);
      if (result.document_status !== "ready") review.reload();
    } catch (err) {
      setError(errorMessage(err, "Could not save your review."));
    } finally {
      setSaving(null);
    }
  }

  return (
    <Modal open onClose={() => { if (!saving) onClose(); }} title="Review curriculum"
      description={document.title} scrollable bodyTabIndex={0}
      footer={selected.length > 0 && (
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="outline" loading={saving === "reject"} disabled={!!saving || review.loading} onClick={() => submit("reject")}>
            Reject selected
          </Button>
          <Button loading={saving === "approve"} disabled={!!saving || review.loading} onClick={() => submit("approve")}>
            Approve selected ({selected.length})
          </Button>
        </div>
      )}>
      {error && <Alert tone="danger">{error}</Alert>}
      {review.error ? <ErrorState message={review.error} onRetry={review.reload} /> : !review.data ? (
        <SkeletonText lines={4} />
      ) : pending.length === 0 ? (
        <p className="text-sm text-muted">There are no pending topics for this document.</p>
      ) : (
        <fieldset disabled={!!saving || review.loading}>
          <legend className="mb-3 text-sm text-muted">Select topics to approve or reject along with their subtopics and learning objectives.</legend>
          <Button size="sm" variant="outline" onClick={() => setChecked(selected.length === pending.length ? [] : pending.map((topic) => topic.id))}>
            {selected.length === pending.length ? "Clear selection" : "Select all topics"}
          </Button>
          <ul className="mt-3 divide-y divide-line">
            {pending.map((topic) => (
              <li key={topic.id} className="space-y-2 py-3">
                <label className="flex items-start gap-2 text-sm font-semibold text-ink">
                  <input type="checkbox" className="mt-1 shrink-0" checked={checked.includes(topic.id)}
                    onChange={(event) => {
                      const checkedNow = event.target.checked;
                      setChecked((current) => checkedNow ? [...current, topic.id] : current.filter((id) => id !== topic.id));
                    }} />
                  {topic.topic}
                </label>
                <div className="ml-5 space-y-2 text-xs text-muted">
                  {(topic.unit !== null || topic.source_page_number !== null) && (
                    <p>{[topic.unit !== null && `Unit ${topic.unit}`, topic.source_page_number !== null && `Page ${topic.source_page_number}`].filter(Boolean).join(" · ")}</p>
                  )}
                  {topic.subtopics.length > 0 && (
                    <ul aria-label="Subtopics" className="list-disc space-y-1 pl-4">
                      {topic.subtopics.map((item) => <li key={item.id}>{item.name}</li>)}
                    </ul>
                  )}
                  {topic.learning_objectives.length > 0 && (
                    <ul aria-label="Learning objectives" className="list-disc space-y-1 pl-4">
                      {topic.learning_objectives.map((item) => <li key={item.id}>{item.statement}</li>)}
                    </ul>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
    </Modal>
  );
}

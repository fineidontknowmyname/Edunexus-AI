"use client";

import { useRef, useState } from "react";
import { FileSearch, GitBranch, ShieldAlert, Sparkles, Tag } from "lucide-react";
import { apiFetch, errorMessage } from "../../lib/api";
import { useAsync } from "../../lib/hooks/useApi";
import type { MisconceptionRule, Subject, TopicGraphResponse, TopicNode, UnclassifiedChunk } from "../../lib/types";
import { Card, CardHeader } from "../ui/Card";
import { Button } from "../ui/Button";
import { Select } from "../ui/Input";
import { Badge } from "../ui/Badge";
import { Alert, EmptyState, ErrorState, SkeletonText } from "../ui/Feedback";
import { TopicGraphEditor } from "./TopicGraphEditor";
import { MisconceptionRulesEditor } from "./MisconceptionRulesEditor";
import { plural } from "../../lib/format";

type Message = { tone: "success" | "danger"; text: string } | null;

interface SubjectData {
  topics: TopicNode[];
  unclassified: UnclassifiedChunk[];
  rules: MisconceptionRule[];
}

export function SubjectWorkspace({ subject, classId }: { subject: Subject; classId?: string }) {
  const data = useAsync<SubjectData>(`subject:${subject.id}:${classId ?? ""}`, async () => {
    const [graph, unclassified, rules] = await Promise.all([
      apiFetch<TopicGraphResponse>(`/subjects/${subject.id}/topic-graph`),
      apiFetch<UnclassifiedChunk[]>(`/subjects/${subject.id}/unclassified${classId ? `?class_id=${encodeURIComponent(classId)}` : ""}`),
      apiFetch<{ rules: MisconceptionRule[] }>(`/subjects/${subject.id}/misconception-rules`),
    ]);
    return { topics: graph.topics, unclassified, rules: rules.rules };
  });
  const [flash, setFlash] = useState<string | null>(null);

  if (data.error && !data.data) return <ErrorState message={data.error} onRetry={data.reload} />;
  if (!data.data || data.loading) {
    return (
      <Card>
        <SkeletonText lines={6} />
      </Card>
    );
  }

  return (
    <SubjectEditors
      subject={subject}
      initial={data.data}
      flash={flash}
      onSaved={(message) => {
        setFlash(message);
        data.reload();
      }}
    />
  );
}

function SubjectEditors({
  subject,
  initial,
  flash,
  onSaved,
}: {
  subject: Subject;
  initial: SubjectData;
  flash: string | null;
  onSaved: (message: string) => void;
}) {
  const [topics, setTopics] = useState<TopicNode[]>(initial.topics);
  const [editorKey, setEditorKey] = useState(0);
  const [drafting, setDrafting] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [graphMsg, setGraphMsg] = useState<Message>(flash ? { tone: "success", text: flash } : null);
  const fileRef = useRef<HTMLInputElement>(null);

  const [unclassified, setUnclassified] = useState(initial.unclassified);
  const [assignments, setAssignments] = useState<Record<string, string>>({});
  const [tagging, setTagging] = useState<string | null>(null);
  const [tagError, setTagError] = useState<string | null>(null);

  const [rules, setRules] = useState<MisconceptionRule[]>(initial.rules);
  const [rulesKey, setRulesKey] = useState(0);
  const [rulesDrafting, setRulesDrafting] = useState(false);
  const [rulesSaving, setRulesSaving] = useState(false);
  const [rulesMsg, setRulesMsg] = useState<Message>(null);

  const graphDirty = JSON.stringify(topics) !== JSON.stringify(initial.topics);
  const rulesDirty = JSON.stringify(rules) !== JSON.stringify(initial.rules);

  async function handleDraft(files: File[]) {
    if (!files.length) return;
    setDrafting(true);
    setGraphMsg(null);
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    if (files.length === 1) {
      form.append("file", files[0]);
    }
    try {
      const res = await apiFetch<TopicGraphResponse>(`/subjects/${subject.id}/syllabus`, { method: "POST", body: form });
      setTopics(res.topics);
      setEditorKey((k) => k + 1);
      const fileNote = files.length > 1 ? ` across ${files.length} pages/files` : "";
      setGraphMsg({ tone: "success", text: `Drafted ${plural(res.topics.length, "topic")}${fileNote}. Review and edit, then confirm to activate curriculum.` });
    } catch (err) {
      setGraphMsg({ tone: "danger", text: errorMessage(err, "Drafting failed.") });
    } finally {
      setDrafting(false);
    }
  }

  async function handleConfirm() {
    setConfirming(true);
    setGraphMsg(null);
    try {
      const res = await apiFetch<{ topic_count: number }>(`/subjects/${subject.id}/topic-graph`, { method: "PUT", body: { topics } });
      onSaved(`Saved ${plural(res.topic_count, "topic")}.`);
    } catch (err) {
      setGraphMsg({ tone: "danger", text: errorMessage(err, "Couldn't save the topic graph.") });
      setConfirming(false);
    }
  }

  async function tagChunk(chunkId: string) {
    const topic = assignments[chunkId] || topics[0]?.topic;
    if (!topic) return;
    setTagging(chunkId);
    setTagError(null);
    try {
      await apiFetch(`/chunks/${chunkId}/topic`, { method: "PATCH", body: { topic } });
      setUnclassified((prev) => prev.filter((c) => c.chunk_id !== chunkId));
    } catch (err) {
      setTagError(errorMessage(err, "Couldn't tag that passage."));
    } finally {
      setTagging(null);
    }
  }

  async function handleDraftRules() {
    setRulesDrafting(true);
    setRulesMsg(null);
    try {
      const res = await apiFetch<{ rules: MisconceptionRule[] }>(`/subjects/${subject.id}/misconception-rules/draft`, { method: "POST" });
      setRules(res.rules);
      setRulesKey((k) => k + 1);
      setRulesMsg({ tone: "success", text: `Drafted ${plural(res.rules.length, "rule")}. Review, then save.` });
    } catch (err) {
      setRulesMsg({ tone: "danger", text: errorMessage(err, "Drafting failed.") });
    } finally {
      setRulesDrafting(false);
    }
  }

  async function handleSaveRules() {
    setRulesSaving(true);
    setRulesMsg(null);
    try {
      const res = await apiFetch<{ rule_count: number }>(`/subjects/${subject.id}/misconception-rules`, { method: "PUT", body: { rules } });
      setRulesMsg({ tone: "success", text: `Saved ${plural(res.rule_count, "rule")}.` });
    } catch (err) {
      setRulesMsg({ tone: "danger", text: errorMessage(err, "Couldn't save rules.") });
    } finally {
      setRulesSaving(false);
    }
  }

  return (
    <>
      <Card>
        <CardHeader
          icon={<GitBranch className="h-4 w-4" />}
          title={`Topic graph · ${subject.name}`}
          description="Topics, their prerequisites and related concepts."
          actions={
            <>
              {graphDirty && <Badge tone="amber" dot>Unsaved changes</Badge>}
              <input
                ref={fileRef}
                id="syllabus-file"
                type="file"
                multiple
                accept=".pdf,.docx,.jpg,.jpeg,.png,.pptx,.txt"
                className="sr-only"
                disabled={drafting}
                onChange={(e) => {
                  const files = e.target.files;
                  if (files && files.length > 0) handleDraft(Array.from(files));
                  e.target.value = "";
                }}
              />
              <Button variant="secondary" size="sm" loading={drafting} onClick={() => fileRef.current?.click()} icon={<Sparkles className="h-3.5 w-3.5" aria-hidden />}>
                {drafting ? "Extracting & Drafting…" : "Draft from syllabus"}
              </Button>
            </>
          }
        />
        <p className="-mt-2 mb-4 text-xs text-tertiary">
          Supports PDF, Word (.docx), and syllabus photos/scans/screenshots (.jpg, .jpeg, .png). Nothing is saved or activated until you review, edit and confirm.
        </p>

        <TopicGraphEditor key={editorKey} topics={topics} onChange={setTopics} />

        {graphMsg && <Alert tone={graphMsg.tone} className="mt-4">{graphMsg.text}</Alert>}

        <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-subtle pt-4">
          <Button onClick={handleConfirm} loading={confirming} disabled={topics.length === 0 || !graphDirty}>
            Confirm topic graph
          </Button>
          {graphDirty && (
            <Button
              variant="ghost"
              onClick={() => {
                setTopics(initial.topics);
                setEditorKey((k) => k + 1);
                setGraphMsg(null);
              }}
            >
              Discard changes
            </Button>
          )}
          <span className="text-xs text-tertiary">{plural(topics.length, "topic")}</span>
        </div>
      </Card>

      <Card>
        <CardHeader
          icon={<FileSearch className="h-4 w-4" />}
          title="Unclassified content"
          description="Passages that didn't match a topic during indexing. Assign each one so it shows up in the right place."
          actions={unclassified.length > 0 ? <Badge tone="amber">{unclassified.length} to review</Badge> : undefined}
        />
        {tagError && <Alert tone="danger" className="mb-3">{tagError}</Alert>}
        {unclassified.length === 0 ? (
          <EmptyState compact icon={<Tag className="h-5 w-5" />} title="Everything is classified" description="New uploads that don't match a topic will appear here." />
        ) : topics.length === 0 ? (
          <p className="text-sm text-tertiary">Add topics above before assigning passages.</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {unclassified.map((c) => (
              <li key={c.chunk_id} className="rounded-lg border border-subtle p-4">
                <p className="text-xs text-tertiary">
                  {c.document_title} · Unit {c.unit ?? "—"} · Ch {c.chapter ?? "—"}
                </p>
                <p className="mt-1.5 line-clamp-4 text-sm text-secondary">{c.text_preview}…</p>
                <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
                  <Select
                    label="Assign to topic"
                    srOnlyLabel
                    value={assignments[c.chunk_id] ?? topics[0]?.topic ?? ""}
                    onChange={(e) => setAssignments((prev) => ({ ...prev, [c.chunk_id]: e.target.value }))}
                    wrapperClassName="sm:w-64"
                  >
                    {topics.map((t) => (
                      <option key={t.topic} value={t.topic}>{t.topic}</option>
                    ))}
                  </Select>
                  <Button variant="secondary" loading={tagging === c.chunk_id} disabled={tagging !== null} onClick={() => tagChunk(c.chunk_id)}>
                    Assign topic
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {topics.length > 0 && (
        <Card>
          <CardHeader
            icon={<ShieldAlert className="h-4 w-4" />}
            title="Misconception rules"
            description="Keyword rules that log a misconception when a wrong answer matches, at zero AI cost. Anything unmatched falls back to the AI check."
            actions={
              <>
                {rulesDirty && <Badge tone="amber" dot>Unsaved</Badge>}
                <Button variant="secondary" size="sm" loading={rulesDrafting} onClick={handleDraftRules} icon={<Sparkles className="h-3.5 w-3.5" aria-hidden />}>
                  Draft from topics
                </Button>
              </>
            }
          />
          <MisconceptionRulesEditor key={rulesKey} topics={topics} rules={rules} onChange={setRules} />
          {rulesMsg && <Alert tone={rulesMsg.tone} className="mt-4">{rulesMsg.text}</Alert>}
          <div className="mt-5 border-t border-subtle pt-4">
            <Button onClick={handleSaveRules} loading={rulesSaving} disabled={!rulesDirty}>
              Save rules
            </Button>
          </div>
        </Card>
      )}
    </>
  );
}

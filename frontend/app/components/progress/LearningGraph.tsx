"use client";

import { useState } from "react";
import Link from "next/link";
import { BarChart3 } from "lucide-react";
import { formatDate, percent } from "../../lib/format";
import { useApi } from "../../lib/hooks/useApi";
import type { DashboardMasteryEntry, TopicEvidenceAttempt } from "../../lib/types";
import { EmptyState, ErrorState, SkeletonText } from "../ui/Feedback";
import { MasteryBar } from "./MasteryBar";

export function LearningGraph({ classId, mastery, syllabusTopics }: {
  classId: string;
  mastery: DashboardMasteryEntry[];
  syllabusTopics: string[];
}) {
  const assessed = new Set(mastery.filter((item) => item.attempts > 0).map((item) => item.topic.toLowerCase()));
  const unassessed = syllabusTopics.filter((topic) => !assessed.has(topic.toLowerCase()));
  if (mastery.length === 0 && unassessed.length === 0) {
    return (
      <EmptyState
        compact
        icon={<BarChart3 className="h-5 w-5" />}
        title="No quiz attempts yet"
        description="Take a quiz to start tracking your mastery by topic."
        action={
          <Link href="/quiz" className="font-mono text-xs uppercase tracking-[0.06em] text-accent-red hover:underline">
            Browse quizzes
          </Link>
        }
      />
    );
  }

  const sorted = mastery.filter((item) => item.attempts > 0).sort((a, b) => a.score - b.score);

  return (
    <div className="grid gap-x-8 gap-y-5 md:grid-cols-2">
      {sorted.map((m) => (
        <TopicMasteryDetails key={m.topic} classId={classId} mastery={m} />
      ))}
      {unassessed.map((topic) => (
        <div key={topic} className="rounded border border-line p-3.5">
          <p className="font-serif text-ink">{topic}</p>
          <p className="mt-1 text-sm text-muted">Insufficient evidence · no scored attempts</p>
        </div>
      ))}
    </div>
  );
}

function TopicMasteryDetails({ classId, mastery }: { classId: string; mastery: DashboardMasteryEntry }) {
  const [open, setOpen] = useState(false);
  const params = new URLSearchParams({ class_id: classId, topic: mastery.topic });
  const evidence = useApi<{ attempts: TopicEvidenceAttempt[] }>(open ? `/progress/topic-evidence?${params}` : null);

  return (
    <div className="min-w-0">
      <MasteryBar
        topic={mastery.topic}
        score={mastery.score}
        trend={mastery.trend}
        needsReview={mastery.score < 0.6}
        attempts={mastery.attempts}
      />
      <details className="mt-1 px-2" onToggle={(event) => setOpen(event.currentTarget.open)}>
        <summary className="cursor-pointer py-2 text-sm font-medium">View evidence<span className="sr-only"> for {mastery.topic}</span></summary>
        {evidence.error ? <ErrorState message={evidence.error} onRetry={evidence.reload} /> : evidence.data ? (
          evidence.data.attempts.length ? (
            <ul className="divide-y divide-line">
              {evidence.data.attempts.map((attempt) => (
                <li key={attempt.attempt_id} className="py-2 text-sm">
                  <Link className="font-medium underline-offset-2 hover:underline" href={`/quiz/${attempt.quiz_id}/attempt/${attempt.attempt_id}?origin=recommendations`}>
                    {attempt.quiz_title}
                  </Link>
                  <p className="text-muted">
                    {[
                      formatDate(attempt.completed_at),
                      `${percent(attempt.score)} on this topic`,
                      attempt.assistance === "reported_used" ? "Help reported" : attempt.assistance === "reported_unassisted" ? "No help reported" : "Assistance unrecorded",
                    ].filter(Boolean).join(" · ")}
                  </p>
                </li>
              ))}
            </ul>
          ) : <p className="pb-2 text-sm text-muted">No matching quiz attempts are available for this estimate.</p>
        ) : open && <SkeletonText lines={2} />}
      </details>
    </div>
  );
}

"use client";

import { useState } from "react";
import { useApi } from "../../lib/hooks/useApi";
import { useActiveClass } from "../../lib/hooks/useActiveClass";
import type { LearningNextAction, LearningPathResponse } from "../../lib/types";
import { TopicQuizPrepModal } from "../quiz/TopicQuizPrepModal";
import { Button, ButtonLink } from "../ui/Button";
import { Card, CardHeader } from "../ui/Card";
import { ErrorState, SkeletonText } from "../ui/Feedback";
import { guidedSessionHref } from "./RecommendationPanel";

const ACTION_LABEL: Record<LearningNextAction["kind"], string> = {
  baseline: "Start a topic check",
  advance: "Start the next topic",
  prerequisite: "Review the prerequisite",
  guided_review: "Review with the tutor",
  practice: "Try fresh practice",
  recall: "Start a recall check",
  browse: "Browse quizzes",
};

export function NextLearningAction({ classId, className, path }: { classId: string; className?: string; path: LearningPathResponse }) {
  const [practiceOpen, setPracticeOpen] = useState(false);
  const [, setActive] = useActiveClass(null);
  const action = path.next_action;
  if (!action) return null;

  const topic = action.topic;
  const entry = path.path.find((item) => item.topic === topic);
  const guided = action.kind === "prerequisite" || action.kind === "guided_review";
  const href = guided && topic ? guidedSessionHref(topic) : "/quiz";

  return (
    <Card>
      <CardHeader title="Do this next" />
      {topic && <p className="font-serif text-xl text-ink">{topic}</p>}
      <p className="mt-1 text-sm text-muted">{action.reason}</p>
      <div className="mt-4">
        {guided || action.kind === "browse" || !topic ? (
          <ButtonLink href={href} onClick={() => setActive(classId)}>{ACTION_LABEL[action.kind]}</ButtonLink>
        ) : (
          <Button onClick={() => setPracticeOpen(true)}>{ACTION_LABEL[action.kind]}</Button>
        )}
      </div>
      {topic && practiceOpen && (
        <TopicQuizPrepModal open onClose={() => setPracticeOpen(false)} context={{
          topic,
          class_id: classId,
          class_name: className,
          mastery_score: entry?.attempts ? entry.mastery_score : null,
          attempts: entry?.attempts ?? 0,
        }} />
      )}
    </Card>
  );
}

export function ClassNextLearningAction({ classId, className }: { classId: string; className?: string }) {
  const path = useApi<LearningPathResponse>(`/progress/path?class_id=${encodeURIComponent(classId)}`);
  if (path.error) return <ErrorState message="Could not load your next learning action." onRetry={path.reload} />;
  if (!path.data) return <SkeletonText lines={2} />;
  return <NextLearningAction classId={classId} className={className} path={path.data} />;
}

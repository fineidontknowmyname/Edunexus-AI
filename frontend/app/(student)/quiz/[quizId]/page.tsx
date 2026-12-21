"use client";

import { Suspense, useEffect, useEffectEvent, useRef, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { CheckCircle2, ListChecks, Lock, Send } from "lucide-react";
import { apiFetch, ApiError, errorMessage } from "../../../lib/api";
import { useApi } from "../../../lib/hooks/useApi";
import { useClasses } from "../../../lib/hooks/useClasses";
import { formatDateTime } from "../../../lib/format";
import type { AssessmentDraft, QuizAttemptResult, QuizDetail } from "../../../lib/types";
import { Button } from "../../../components/ui/Button";
import { Alert, EmptyState, ErrorState, PageSkeleton } from "../../../components/ui/Feedback";
import { PageContainer, PageHeader } from "../../../components/ui/PageHeader";
import { ProgressBar } from "../../../components/ui/Stat";
import { QuizQuestion } from "../../../components/quiz/QuizQuestion";
import { QuizResults } from "../../../components/quiz/QuizResults";
import { ReflectionPrompt } from "../../../components/reflection/ReflectionPrompt";

export default function QuizTakePage() {
  const { quizId } = useParams<{ quizId: string }>();
  return (
    <Suspense fallback={<PageContainer width="narrow"><PageSkeleton cards={3} /></PageContainer>}>
      <QuizTakeInner key={quizId} />
    </Suspense>
  );
}

function sameAnswers(first: AssessmentDraft["answers"], second: AssessmentDraft["answers"]) {
  return Object.keys(first).length === Object.keys(second).length
    && Object.keys(first).every((key) => JSON.stringify(first[key]) === JSON.stringify(second[key]));
}

function QuizTakeInner() {
  const router = useRouter();
  const params = useParams<{ quizId: string }>();
  const searchParams = useSearchParams();
  const topicParam = searchParams.get("topic");
  const originParam = searchParams.get("origin");

  const quizQuery = useApi<QuizDetail>(`/quizzes/${params.quizId}`);
  const classes = useClasses();
  const [answers, setAnswers] = useState<Record<string, string | string[]>>(() => {
    if (typeof window === "undefined") return {};
    try {
      const saved = sessionStorage.getItem(`quiz_in_progress_${params.quizId}`);
      if (saved) {
        return JSON.parse(saved);
      }
    } catch {
      // ignore storage errors
    }
    return {};
  });
  const [result, setResult] = useState<QuizAttemptResult | null>(null);
  const [timedQuiz, setTimedQuiz] = useState<QuizDetail | null>(null);
  const [draft, setDraft] = useState<AssessmentDraft | null>(null);
  const [draftSaving, setDraftSaving] = useState(false);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [draftConflict, setDraftConflict] = useState(false);
  const draftInFlight = useRef(false);
  const [starting, setStarting] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [submitting, setSubmitting] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [assistance, setAssistance] = useState("");
  const [error, setError] = useState<{ message: string; duplicate: boolean } | null>(null);
  const inFlight = useRef(false);
  const submissionKey = useRef<string | null>(null);

  const quiz = timedQuiz ?? quizQuery.data;
  const deadline = timedQuiz?.deadline_at ? Date.parse(timedQuiz.deadline_at) : null;
  const expired = deadline !== null && now >= deadline;
  const attemptKey = timedQuiz?.attempt_id
    ? `quiz_in_progress_${timedQuiz.attempt_id}`
    : `quiz_in_progress_${params.quizId}`;
  const draftDirty = draft !== null && !sameAnswers(answers, draft.answers);

  useEffect(() => {
    if (deadline === null) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, [deadline]);

  useEffect(() => {
    try {
      sessionStorage.setItem(attemptKey, JSON.stringify(draft ? { revision: draft.revision, answers } : answers));
    } catch {
      // Server saves still work when browser storage is unavailable.
    }
  }, [answers, attemptKey, draft]);

  const saveDraft = useEffectEvent(async () => {
    if (!draft || !timedQuiz?.attempt_id || draftInFlight.current || inFlight.current || expired) return;
    draftInFlight.current = true;
    setDraftSaving(true);
    try {
      const saved = await apiFetch<AssessmentDraft>(`/quizzes/${params.quizId}/attempts/${timedQuiz.attempt_id}/draft`, {
        method: "PUT", body: { revision: draft.revision, answers }, signal: AbortSignal.timeout(10_000),
      });
      setDraft(saved);
      setDraftError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) setDraftConflict(true);
      setDraftError(errorMessage(err, "Couldn't save your answers."));
    } finally {
      draftInFlight.current = false;
      setDraftSaving(false);
    }
  });

  useEffect(() => {
    if (!draftDirty || draftSaving || draftError || submitting || expired || result) return;
    const timer = window.setTimeout(() => { void saveDraft(); }, 450);
    return () => window.clearTimeout(timer);
  }, [answers, draftDirty, draftSaving, draftError, submitting, expired, result]);

  useEffect(() => {
    if (draftConflict) return;
    const retry = () => setDraftError(null);
    window.addEventListener("online", retry);
    return () => window.removeEventListener("online", retry);
  }, [draftConflict]);

  async function startTimedQuiz(serverOnly = false) {
    setStarting(true);
    setError(null);
    try {
      const attempt = await apiFetch<QuizDetail | { completed: true; attempt_id: string }>(
        `/quizzes/${params.quizId}/start`, { method: "POST" },
      );
      if ("completed" in attempt) {
        router.replace(`/quiz/${params.quizId}/attempt/${attempt.attempt_id}${originParam ? `?origin=${encodeURIComponent(originParam)}` : ""}`);
        return;
      }
      const saved = attempt.draft;
      let recovered = saved?.answers ?? {};
      try {
        const raw = sessionStorage.getItem(`quiz_in_progress_${attempt.attempt_id}`);
        if (!serverOnly && raw) {
          const local = JSON.parse(raw);
          if (local && typeof local === "object" && "revision" in local) {
            if (local.revision === saved?.revision && local.answers) recovered = local.answers;
          } else if (local && (!saved || saved.revision === 0)) {
            recovered = local;
          }
        }
      } catch {
        // The timed attempt can resume without browser storage.
      }
      setAnswers(recovered);
      setDraft(saved ?? null);
      setDraftError(null);
      setDraftConflict(false);
      setNow(Date.now());
      setTimedQuiz(attempt);
    } catch (err) {
      setError({ message: errorMessage(err, "Could not open the assessment."), duplicate: false });
    } finally {
      setStarting(false);
    }
  }

  function handleSelectAnswer(questionId: string, val: string | string[]) {
    setAnswers((prev) => ({ ...prev, [questionId]: val }));
    if (!draftConflict) setDraftError(null);
  }

  const backHref = originParam === "recommendations" ? "/progress" : "/quiz";
  const backLabel = originParam === "recommendations" ? "Back to recommendations" : "All quizzes";

  async function handleSubmit() {
    if (inFlight.current || draftInFlight.current || draftConflict || !quiz || expired) return;
    inFlight.current = true;
    setSubmitting(true);
    setError(null);
    setConfirmOpen(false);
    try {
      if (!timedQuiz && !submissionKey.current) {
        submissionKey.current = crypto.randomUUID();
        try {
          submissionKey.current = sessionStorage.getItem(`${attemptKey}_submission`) ?? submissionKey.current;
          sessionStorage.setItem(`${attemptKey}_submission`, submissionKey.current);
        } catch {
          // Keep the key in memory when session storage is unavailable.
        }
      }
      const res = await apiFetch<QuizAttemptResult>(`/quizzes/${params.quizId}/attempt`, {
        method: "POST",
        body: {
          answers,
          ...(timedQuiz?.attempt_id ? { attempt_id: timedQuiz.attempt_id } : {}),
          ...(draft ? { draft_revision: draft.revision } : {}),
          ...(!timedQuiz && submissionKey.current ? { submission_key: submissionKey.current } : {}),
          ...(quiz.topic_practice && assistance ? { assistance_used: assistance === "used" } : {}),
        },
      });
      try {
        sessionStorage.removeItem(attemptKey);
        sessionStorage.removeItem(`${attemptKey}_submission`);
      } catch {
        // ignore storage errors
      }
      if (res.attempt_id) {
        router.replace(`/quiz/${params.quizId}/attempt/${res.attempt_id}${originParam ? `?origin=${originParam}` : ""}`);
      } else {
        setResult(res);
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    } catch (err) {
      const conflict = err instanceof ApiError && err.status === 409;
      const duplicate = !timedQuiz && conflict;
      if (timedQuiz && conflict) {
        setDraftConflict(true);
        setDraftError(errorMessage(err, "Reload the saved answers before submitting."));
        return;
      }
      if (duplicate) {
        try {
          sessionStorage.removeItem(attemptKey);
          sessionStorage.removeItem(`${attemptKey}_submission`);
        } catch {
          // ignore
        }
      }
      setError({
        message: errorMessage(err, duplicate ? "This attempt was already submitted." : "Submission failed. Please try again."),
        duplicate,
      });
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  if (quizQuery.error) {
    return (
      <PageContainer width="narrow">
        <PageHeader title="Quiz" back={{ href: backHref, label: backLabel }} />
        <ErrorState message={quizQuery.error} onRetry={quizQuery.reload} />
      </PageContainer>
    );
  }
  if (!quiz) {
    return (
      <PageContainer width="narrow">
        <PageSkeleton cards={3} />
      </PageContainer>
    );
  }

  if (quiz.time_limit_minutes && !timedQuiz) {
    return (
      <PageContainer width="narrow">
        <PageHeader title={quiz.title} back={{ href: backHref, label: backLabel }} />
        <p className="mb-4 text-sm text-muted">
          You have {quiz.time_limit_minutes} minutes once you start. Leaving this page does not pause the timer.
        </p>
        {error && <Alert tone="danger">{error.message}</Alert>}
        <Button onClick={() => { void startTimedQuiz(); }} loading={starting}>Start or resume assessment</Button>
      </PageContainer>
    );
  }

  if (result) {
    const attemptClass = classes.data?.find((item) => item.id === (result.class_id ?? quiz.class_id));
    const topicEntries = Object.entries(result.topic_scores);
    const weakestTopic = topicEntries.length === 0 ? null : topicEntries.reduce((a, b) => (b[1] < a[1] ? b : a))[0];

    return (
      <PageContainer width="narrow">
        <PageHeader
          eyebrow={topicParam ? `Topic Assessment Results · ${topicParam}` : "Results"}
          title={quiz.title}
          back={{ href: backHref, label: backLabel }}
        />
        <QuizResults result={result} quiz={quiz} />
        {attemptClass && <ReflectionPrompt classId={attemptClass.id} subjectId={attemptClass.subject_id} topic={weakestTopic} />}
      </PageContainer>
    );
  }

  const answered = quiz.questions.filter((q) => {
    const a = answers[q.id];
    if (Array.isArray(a)) return a.length > 0;
    return Boolean(a);
  }).length;
  const total = quiz.questions.length;
  const allAnswered = total > 0 && answered === total;

  return (
    <PageContainer width="narrow">
      <PageHeader
        eyebrow={topicParam ? `Topic Assessment Scope: ${topicParam}` : undefined}
        title={quiz.title}
        description={
          topicParam
            ? `Evaluating core concepts and learning objectives for ${topicParam}.`
            : "Carefully answer each question below. You can change answers until you finalize your submission."
        }
        back={{ href: backHref, label: backLabel }}
      />

      {deadline !== null && (
        <div className="mb-4 text-sm text-muted">
          {expired ? "Time expired." : `${Math.ceil((deadline - now) / 60_000)} min remaining`}
        </div>
      )}
      {Boolean(quiz.held_question_count && quiz.held_question_count > 0) && (
        <div className="mb-4 rounded-[2px] border border-warning/30 bg-warning/10 p-3.5 text-xs text-ink flex items-start gap-3">
          <Lock className="h-4 w-4 text-warning shrink-0 mt-0.5" />
          <div className="flex-1">
            <span className="font-semibold text-ink">
              {quiz.held_question_count} question{quiz.held_question_count === 1 ? " is" : "s are"} held back:
            </span>{" "}
            Review the topic, then complete topic practice without help. Get at least two new questions right and report that you worked without help.
            <div className="mt-1.5">
              <Link href="/path" className="font-mono text-[10px] uppercase tracking-wider text-red hover:underline">
                Open learning path ↗
              </Link>
            </div>
          </div>
        </div>
      )}

      {total === 0 ? (
        Boolean(quiz.held_question_count && quiz.held_question_count > 0) ? (
          <EmptyState
            icon={<Lock className="h-6 w-6 text-warning" />}
            title="Questions held back by tutor"
            description="Review the topic, then complete topic practice without help. Get at least two new questions right and report that you worked without help."
            action={
              <Link href="/path" className="font-mono text-[10px] uppercase tracking-wider text-red hover:underline">
                Open learning path ↗
              </Link>
            }
          />
        ) : (
          <EmptyState
            icon={<ListChecks className="h-5 w-5" />}
            title="No questions available right now"
            description="Some questions may be hidden or pending approval. Try another quiz or visit your learning path."
            action={<Link href="/path" className="text-sm font-medium text-accent-red hover:underline">Open learning path</Link>}
          />
        )
      ) : (
        <>
          <div className="flex flex-col gap-4">
            {quiz.questions.map((q, i) => (
              <QuizQuestion
                key={q.id}
                question={q}
                index={i}
                total={total}
                selected={answers[q.id] ?? null}
                onSelect={(val) => handleSelectAnswer(q.id, val)}
                disabled={submitting || expired || draftConflict || starting}
              />
            ))}
          </div>

          <div className="sticky bottom-4 z-10 border border-line bg-surface/95 backdrop-blur-[10px] p-4 rounded-[3px] shadow-shadow">
            {draftError && (
              <Alert tone="warning" className="mb-3" action={draftConflict ? (
                <Button size="sm" variant="outline" loading={starting} onClick={() => { void startTimedQuiz(true); }}>Reload saved answers</Button>
              ) : !expired ? (
                <Button size="sm" variant="outline" onClick={() => setDraftError(null)}>Retry saving</Button>
              ) : undefined}>
                {draftError}
              </Alert>
            )}
            {draft && !draftError && !expired && (
              <p role="status" className="mb-2 text-xs text-muted">
                {draftSaving ? "Saving answers…" : draftDirty ? "Changes waiting to save" : draft.saved_at
                  ? `Answers saved · ${formatDateTime(draft.saved_at)}` : "Answers will be saved as you work."}
              </p>
            )}
            {error && (
              <Alert
                tone={error.duplicate ? "warning" : "danger"}
                className="mb-3"
                action={error.duplicate ? <Link href={backHref} className="text-sm font-medium underline">{backLabel}</Link> : undefined}
              >
                {error.message}
              </Alert>
            )}

            {confirmOpen && (
              <>
              {quiz.topic_practice && (
                <label className="mb-3 flex flex-wrap items-center gap-2 text-sm">
                  Did you use notes, hints or another person’s help?
                  <select className="rounded border border-line bg-surface p-1" value={assistance} onChange={(event) => setAssistance(event.target.value)}>
                    <option value="">Prefer not to say</option>
                    <option value="used">Yes</option>
                    <option value="unassisted">No</option>
                  </select>
                </label>
              )}
              <div className="mb-3 rounded-[2px] border border-line bg-surface2 p-3 text-xs text-ink flex items-center justify-between gap-3">
                <span className="font-mono text-[11px] uppercase tracking-[0.04em]">
                  Ready to submit? Answered <strong className="text-accent-red">{answered}</strong> of <strong>{total}</strong> questions.
                </span>
                <div className="flex gap-2 shrink-0">
                  <Button size="sm" variant="outline" onClick={() => setConfirmOpen(false)}>
                    Review more
                  </Button>
                  <Button size="sm" variant="primary" disabled={draftSaving || draftConflict || starting || expired} loading={submitting} onClick={handleSubmit} icon={<CheckCircle2 className="h-3.5 w-3.5" />}>
                    Confirm Submit
                  </Button>
                </div>
              </div>
              </>
            )}

            <div className="flex items-center gap-4">
              <div className="min-w-0 flex-1">
                <p className="text-[11px] font-mono uppercase tracking-[0.06em] text-muted" aria-live="polite">
                  {answered} of {total} answered
                </p>
                <ProgressBar value={total ? answered / total : 0} label="Questions answered" className="mt-1.5" />
              </div>
              <Button
                variant="primary"
                onClick={() => setConfirmOpen(true)}
                disabled={answered === 0 || expired || draftSaving || draftConflict || starting || (error?.duplicate ?? false) || confirmOpen}
                loading={submitting}
                icon={<Send className="h-4 w-4" aria-hidden />}
              >
                {submitting ? "Submitting…" : allAnswered ? "Submit quiz" : `Submit (${answered}/${total})`}
              </Button>
            </div>
          </div>
        </>
      )}
    </PageContainer>
  );
}

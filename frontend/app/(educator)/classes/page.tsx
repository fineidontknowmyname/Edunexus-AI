"use client";

import { FormEvent, Suspense, useState } from "react";
import { Users } from "lucide-react";
import { apiFetch, errorMessage } from "../../lib/api";
import { formatDate, plural } from "../../lib/format";
import { useApi } from "../../lib/hooks/useApi";
import { useClasses, useClassParam } from "../../lib/hooks/useClasses";
import type { ClassRow, Subject } from "../../lib/types";
import { ClassJoinCode } from "../../components/educator/ClassJoinCode";
import { ClassPicker } from "../../components/layout/ClassPicker";
import { Button, ButtonLink } from "../../components/ui/Button";
import { Card, CardHeader } from "../../components/ui/Card";
import { Alert, EmptyState, ErrorState, PageSkeleton } from "../../components/ui/Feedback";
import { Input, Select } from "../../components/ui/Input";
import { PageContainer, PageHeader } from "../../components/ui/PageHeader";

interface RosterMember {
  id: string;
  name: string;
  email: string;
  enrolled_at: string;
}

export default function ClassesPage() {
  return <Suspense fallback={<PageContainer><PageSkeleton /></PageContainer>}><ClassesWorkspace /></Suspense>;
}

function ClassesWorkspace() {
  const classes = useClasses();
  const [classId, selectClass] = useClassParam(classes.data);
  const selected = classes.data?.find((item) => item.id === classId);

  function addClass(created: ClassRow) {
    classes.mutate((items) => [...(items ?? []), created]);
    selectClass(created.id);
  }

  return (
    <PageContainer>
      <PageHeader title="Classes" description="Create classes, invite students and open class materials." actions={
        <ClassPicker classes={classes.data ?? []} value={classId} onChange={selectClass} />
      } />
      {classes.error ? <ErrorState message={classes.error} onRetry={classes.reload} /> : !classes.data ? <PageSkeleton /> : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-start">
          {selected ? <ClassDetails key={selected.id} classroom={selected} /> : (
            <EmptyState icon={<Users className="h-5 w-5" />} title="No classes yet" description="Create a class to get a join code and start enrolling students." />
          )}
          <CreateClassCard onCreated={addClass} />
        </div>
      )}
    </PageContainer>
  );
}

function ClassDetails({ classroom }: { classroom: ClassRow }) {
  const roster = useApi<RosterMember[]>(`/classes/${classroom.id}/roster`);
  const scope = `class_id=${encodeURIComponent(classroom.id)}`;
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title={classroom.name} description={classroom.subject ?? "Subject unassigned"} />
        {classroom.join_code && <ClassJoinCode code={classroom.join_code} classTitle={classroom.name} />}
        <div className="mt-4 flex flex-wrap gap-2">
          <ButtonLink href={`/upload?${scope}`} size="sm">Open curriculum</ButtonLink>
          <ButtonLink href={`/insights?${scope}`} variant="outline" size="sm">Class insights</ButtonLink>
          <ButtonLink href={`/quiz-review?${scope}`} variant="outline" size="sm">Quiz review</ButtonLink>
        </div>
      </Card>
      <Card>
        <CardHeader title="Student roster" description={roster.data ? plural(roster.data.length, "enrolled student") : undefined}
          actions={<Button size="sm" variant="outline" loading={roster.loading} onClick={roster.reload}>Refresh roster</Button>} />
        {roster.error ? <ErrorState message={roster.error} onRetry={roster.reload} /> : roster.data?.length === 0 ? (
          <EmptyState compact title="No students enrolled" description="Share the join code so students can enroll." />
        ) : (
          <ul className="divide-y divide-line">
            {roster.data?.map((student) => (
              <li key={student.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                <div className="min-w-0">
                  <p className="font-medium">{student.name}</p>
                  <p className="break-all text-sm text-muted">{student.email}</p>
                </div>
                <ButtonLink href={`/students/${student.id}?${scope}&name=${encodeURIComponent(student.name)}`} variant="outline" size="sm">
                  View progress<span className="sr-only"> for {student.name}</span>
                </ButtonLink>
                <span className="w-full text-xs text-muted">Joined {formatDate(student.enrolled_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

function CreateClassCard({ onCreated }: { onCreated: (created: ClassRow) => void }) {
  const subjects = useApi<Subject[]>("/subjects");
  const [name, setName] = useState("");
  const [subjectId, setSubjectId] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim() || !subjectId || saving) return;
    setSaving(true);
    setError(null);
    try {
      const created = await apiFetch<ClassRow>("/classes/", {
        method: "POST", body: { name: name.trim(), subject_id: subjectId },
      });
      setName("");
      onCreated(created);
    } catch (err) {
      setError(errorMessage(err, "Could not create the class."));
    } finally {
      setSaving(false);
    }
  }

  return <Card>
    <CardHeader title="New class" />
    {subjects.error ? <ErrorState message={subjects.error} onRetry={subjects.reload} /> : (
      <form onSubmit={submit} className="space-y-3">
        <Input label="Class name" value={name} onChange={(event) => setName(event.target.value)} maxLength={500} required />
        <Select label="Subject" value={subjectId} onChange={(event) => setSubjectId(event.target.value)} required disabled={!subjects.data?.length}>
          <option value="">Select a subject</option>
          {subjects.data?.map((subject) => <option key={subject.id} value={subject.id}>{subject.name}</option>)}
        </Select>
        {subjects.data?.length === 0 && <ButtonLink href="/subjects" variant="outline" size="sm">Create a subject</ButtonLink>}
        {error && <Alert tone="danger">{error}</Alert>}
        <Button type="submit" loading={saving} disabled={!name.trim() || !subjectId}>Create class</Button>
      </form>
    )}
  </Card>;
}

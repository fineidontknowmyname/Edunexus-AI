"use client";

import { FormEvent, useState } from "react";
import { BookOpen, FolderTree, Plus } from "lucide-react";
import { apiFetch, errorMessage } from "../../lib/api";
import { useApi } from "../../lib/hooks/useApi";
import type {
  Category,
  Subject,
} from "../../lib/types";
import { Card, CardHeader } from "../../components/ui/Card";
import { Input, Select } from "../../components/ui/Input";
import { Button } from "../../components/ui/Button";
import { Badge } from "../../components/ui/Badge";
import { Alert, EmptyState, ErrorState, PageSkeleton } from "../../components/ui/Feedback";
import { PageContainer, PageHeader } from "../../components/ui/PageHeader";


import { SubjectWorkspace } from "../../components/subjects/SubjectWorkspace";

export default function SubjectsPage() {
  const categories = useApi<Category[]>("/categories");
  const subjects = useApi<Subject[]>("/subjects");
  const [chosenId, setChosenId] = useState<string | null>(null);

  if (categories.error || subjects.error) {
    return (
      <PageContainer>
        <PageHeader title="Subjects & topics" />
        <ErrorState
          message={categories.error ?? subjects.error}
          onRetry={() => {
            categories.reload();
            subjects.reload();
          }}
        />
      </PageContainer>
    );
  }
  if (!categories.data || !subjects.data) {
    return (
      <PageContainer>
        <PageSkeleton />
      </PageContainer>
    );
  }

  const subjectList = subjects.data;
  const selectedId = subjectList.some((s) => s.id === chosenId) ? (chosenId as string) : subjectList[0]?.id ?? "";
  const categoryName = (id: string) => categories.data?.find((c) => c.id === id)?.name ?? "Uncategorised";

  return (
    <PageContainer>
      <PageHeader
        eyebrow="[ 05 / TAXONOMY ]"
        title="Subjects & topics"
        description="Define each subject's topic graph. It drives topic tagging, learning paths and misconception detection."
        actions={
          subjectList.length > 0 ? (
            <Select label="Subject" srOnlyLabel value={selectedId} onChange={(e) => setChosenId(e.target.value)} wrapperClassName="w-full sm:w-72">
              {subjectList.map((s) => (
                <option key={s.id} value={s.id}>
                  {categoryName(s.category_id)} · {s.name}
                </option>
              ))}
            </Select>
          ) : undefined
        }
      />

      <div className="grid gap-6 md:grid-cols-2">
        <CategoriesCard categories={categories.data} onCreated={categories.reload} />
        <CreateSubjectCard
          categories={categories.data}
          onCreated={(s) => {
            subjects.reload();
            setChosenId(s.id);
          }}
        />
      </div>

      {subjectList.length === 0 ? (
        <EmptyState
          icon={<BookOpen className="h-5 w-5" />}
          title="No subjects yet"
          description="Create a category and a subject above, then upload a syllabus to draft its topic graph."
        />
      ) : (
        <SubjectWorkspace key={selectedId} subject={subjectList.find((s) => s.id === selectedId) as Subject} />
      )}
    </PageContainer>
  );
}

function CategoriesCard({ categories, onCreated }: { categories: Category[]; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    setError(null);
    try {
      await apiFetch("/categories", { method: "POST", body: { name: name.trim() } });
      setName("");
      onCreated();
    } catch (err) {
      setError(errorMessage(err, "Couldn't create the category."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader icon={<FolderTree className="h-4 w-4" />} title="Categories" description="Group related subjects." />
      <div className="mb-4 flex flex-wrap gap-1.5">
        {categories.length === 0 ? (
          <span className="text-sm text-tertiary">No categories yet.</span>
        ) : (
          categories.map((c) => <Badge key={c.id}>{c.name}</Badge>)
        )}
      </div>
      <form onSubmit={handleCreate} className="flex flex-col gap-2 sm:flex-row sm:items-start">
        <Input label="New category" srOnlyLabel placeholder="e.g. Computer Science" value={name} onChange={(e) => setName(e.target.value)} wrapperClassName="flex-1" />
        <Button type="submit" variant="secondary" loading={saving} disabled={!name.trim()} icon={<Plus className="h-4 w-4" aria-hidden />}>
          Add
        </Button>
      </form>
      {error && <Alert tone="danger" className="mt-3">{error}</Alert>}
    </Card>
  );
}

function CreateSubjectCard({ categories, onCreated }: { categories: Category[]; onCreated: (s: Subject) => void }) {
  const [name, setName] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const effectiveCategory = categoryId || categories[0]?.id || "";

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (!name.trim() || !effectiveCategory) return;
    setSaving(true);
    setError(null);
    try {
      const created = await apiFetch<Subject>("/subjects", { method: "POST", body: { name: name.trim(), category_id: effectiveCategory } });
      setName("");
      onCreated(created);
    } catch (err) {
      setError(errorMessage(err, "Couldn't create the subject."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader icon={<BookOpen className="h-4 w-4" />} title="New subject" description="Each subject has its own topic graph." />
      <form onSubmit={handleCreate} className="grid gap-3 sm:grid-cols-2">
        <Input label="Subject name" placeholder="e.g. Operating Systems" value={name} onChange={(e) => setName(e.target.value)} />
        <Select label="Category" value={effectiveCategory} onChange={(e) => setCategoryId(e.target.value)} disabled={categories.length === 0}>
          {categories.length === 0 && <option value="">Create a category first</option>}
          {categories.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </Select>
        <div className="sm:col-span-2">
          <Button type="submit" loading={saving} disabled={!name.trim() || !effectiveCategory}>
            Create subject
          </Button>
        </div>
      </form>
      {error && <Alert tone="danger" className="mt-3">{error}</Alert>}
    </Card>
  );
}

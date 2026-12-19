"use client";

import { useState } from "react";
import { Copy } from "lucide-react";
import { Button } from "../ui/Button";

export function ClassJoinCode({ code, classTitle }: { code: string; classTitle: string }) {
  const [feedback, setFeedback] = useState("");

  async function copyCode() {
    try {
      await navigator.clipboard.writeText(code);
      setFeedback("Code copied.");
    } catch {
      setFeedback("Select and copy the code manually.");
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1" role="group" aria-label={`Join code for ${classTitle}`}>
      <span className="text-xs text-muted">Join code</span>
      <code className="select-all rounded-sm border border-line bg-surface2 px-2 py-1 text-sm tracking-wider text-ink">{code}</code>
      <Button size="sm" variant="outline" onClick={copyCode} icon={<Copy className="h-3.5 w-3.5" aria-hidden />}>
        Copy code
      </Button>
      <span role="status" className="text-xs text-muted">{feedback}</span>
    </div>
  );
}

import { useState } from "react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import rehypeSanitize from "rehype-sanitize"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"

type MarkdownFieldProps = {
  id: string
  label: string
  value: string
  onChange: (v: string) => void
  placeholder?: string
}

const MarkdownField = ({
  id,
  label,
  value,
  onChange,
  placeholder,
}: MarkdownFieldProps) => {
  const [preview, setPreview] = useState(false)

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor={id}>{label}</Label>
        <Button
          type="button"
          variant="link"
          size="xs"
          className="px-0 text-muted-foreground hover:text-foreground"
          onClick={() => setPreview((p) => !p)}
        >
          {preview ? "Edit" : "Preview"}
        </Button>
      </div>
      {preview ? (
        <div className="min-h-[80px] w-full rounded-md border border-input bg-background px-3 py-2 text-sm prose prose-sm max-w-none">
          {value.trim() ? (
            <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeSanitize]}>{value}</ReactMarkdown>
          ) : (
            <span className="text-muted-foreground italic">Nothing to preview</span>
          )}
        </div>
      ) : (
        <Textarea
          id={id}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className="min-h-[80px]"
        />
      )}
    </div>
  )
}

export default MarkdownField

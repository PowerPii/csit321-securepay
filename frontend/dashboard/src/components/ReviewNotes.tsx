// Notes recorded on a review (UC-40 integrity outcome, UC-42 escalated operation, UC-46
// self-check action). Every note is kept in the audit log; the list shows the newest first.
import { Box, Button, Stack, TextField, Typography } from "@mui/material";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { post, type ReviewNote } from "../api/client";
import { longDate } from "../format";
import { ErrorAlert } from "./ui";

export function NoteList({ notes, empty }: { notes: ReviewNote[] | undefined; empty?: string }) {
  if (!notes?.length) return empty ? <Typography variant="body2" color="text.secondary">{empty}</Typography> : null;
  return (
    <Stack component="ul" gap={1} sx={{ listStyle: "none", p: 0, m: 0 }}>
      {notes.map((n, i) => (
        <Box component="li" key={`${n.at}-${i}`} sx={{ borderLeft: "3px solid #8a8a8a", pl: 1.25 }}>
          <Typography variant="body2" sx={{ whiteSpace: "pre-wrap" }}>{n.note}</Typography>
          <Typography variant="caption" color="text.secondary">{n.by} · {longDate(n.at)}</Typography>
        </Box>
      ))}
    </Stack>
  );
}

export function AddNote<T>({ path, label, button, onSaved }: {
  path: string; label: string; button: string; onSaved: (data: T) => void;
}) {
  const [note, setNote] = useState("");
  const [missing, setMissing] = useState(false);
  const save = useMutation({
    mutationFn: () => post<T>(path, { note }),
    onSuccess: (data) => { setNote(""); onSaved(data); },
  });
  return (
    <Stack gap={1} mt={1}>
      <TextField label={label} multiline minRows={2} value={note} inputProps={{ maxLength: 1000 }}
        onChange={(e) => { setNote(e.target.value); setMissing(false); }}
        error={missing} helperText={missing ? "Write a note before you save." : "Kept in the audit log; it cannot be edited later."} />
      <ErrorAlert error={save.error} />
      <Box>
        <Button variant="outlined" disabled={save.isPending}
          onClick={() => (note.trim() ? save.mutate() : setMissing(true))}>{button}</Button>
      </Box>
    </Stack>
  );
}

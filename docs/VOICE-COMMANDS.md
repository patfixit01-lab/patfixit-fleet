# Voice input

**Dictation writes text. It never runs anything.** This is a property of the code, not a setting.

## Flow

```text
Hold to talk -> transcript in an edit box -> user edits
      -> "Insert": text goes to the prompt, without Enter
      -> user reads it in the terminal
      -> user presses Enter, a separate key
```

## Rules

1. The function that inserts a transcript removes every control character, including line breaks, tabs and escape codes. **Without a line break, the shell doesn't start the command.**
2. If a transcript had several lines, they are joined with spaces and the box says so.
3. Insert and Enter are different buttons with a distance between them. No setting joins them, and no spoken word such as "enter" or "run" is treated as a key.
4. Insert only works while a prompt is visible. A full-screen program, such as `vim` or `less`, reads each letter as a command, so there the text stays in the box for copying. Fleet can't always recognize this, so the box also says where the text will go.
5. The microphone is only on while the button is held, with a visible sign.
6. Text that looks destructive (`rm`, `dd`, `mkfs`, `poweroff`, `>` on a device) gets a warning. The list is a reminder. It can't know every command.
7. **Never dictate a password.** Voice is turned off when the prompt asks for one, as far as that can be seen.

Rule 1 has its own tests, with real shells: `bash`, `zsh`, `sh` and `python3`. Each one checks that nothing ran.

## Speech recognition

| Option | Audio goes to | Verdict |
|---|---|---|
| **Phone's recognizer, on the device** | Nowhere | **Choice for the native app**, through `expo-speech-recognition` with on-device recognition required |
| Phone keyboard's own microphone | Depends on the phone's settings | Works in the web app today with nothing to build. Text still lands in the edit box |
| Browser's speech recognition | Often the browser maker's servers | Off. Offered only with a clear note |
| Whisper on your own server | Your server | Later, if commands are recognized too poorly |

If the phone has no on-device model for the language, the app says so. It doesn't switch to the cloud by itself.

## Limits

General speech recognition is weak on commands: `systemctl`, flags, paths and mixed case. Two things help, and neither acts on its own:

- a word list with the names of your hosts and apps;
- spoken forms such as "dash dash" and "slash", shown as `--` and `/` in the edit box.

Expect to edit most longer commands. Voice is most useful for searching logs, writing a question for the assistant, and starting a saved action, which then goes through the normal approval.

## Where it fits

| Step | Where |
|---|---|
| Edit box in the web app, filled by the phone keyboard's microphone | With the first text fields |
| Dictation button in the native app | Native app phase |
| Dictation into a terminal | Only with a terminal of our own. In Termix, its own behaviour applies and has to be tested |

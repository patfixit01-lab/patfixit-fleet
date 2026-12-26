# Voice dictation

Status: approved on 25 December 2026, not built yet. "Voice commands" here means **dictated text**. Nothing you say is ever run by itself.

## The rule

1. You speak.
2. The text appears in an **edit box**, not in the terminal.
3. You read and correct it.
4. You tap **Insert**. The text goes to the prompt **without Enter**.
5. You press Enter yourself, in the terminal.

Insert and Enter are always two separate steps. There is no setting that joins them.

```mermaid
sequenceDiagram
  actor You
  participant Mic as Speech recognition
  participant Box as Edit box
  participant Term as Terminal
  You->>Mic: hold to talk
  Mic-->>Box: text (still changing)
  Mic-->>Box: final text
  You->>Box: check and correct
  You->>Box: Insert
  Box->>Term: one line, no Enter
  You->>Term: Enter
```

## Safety details

- Line breaks and control characters are removed. **A line break would run the command**, so this is the most important check. It happens again right before sending.
- Bracketed paste is used where the shell supports it, but is never relied on alone.
- Invisible and look-alike characters are marked.
- The box shows the host name. If you switch tabs, it asks which one you mean.
- Insert is blocked while a password is asked for, where that can be detected. Do not dictate passwords.
- Audio is not stored. Text is not logged by Fleet.
- Words such as `rm`, `dd`, `mkfs` or `purge` get a visible warning. That is a reminder, not a protection.

## How to build it

| Option | For | Against | Order |
|---|---|---|---|
| **A. Phone keyboard's microphone** in the Termix app | Nothing to build | Text goes straight to the prompt, without an edit box. Must be tested for line breaks | Test first |
| **B. Small Termix plugin** with the edit box | Meets every rule; works in web and phone app. The plugin guide lists `sendInput` and `paste` for the active terminal | Two open checks: phone plugin views load alone, so they may not reach the terminal; microphone access in plugin views is not documented. The keyboard's microphone would still work inside the box | **Preferred** |
| **C. Contribute it to Termix** | Best experience, others maintain it too | The maintainers decide | If B fails on the phone |
| **D. Own Expo app** with `expo-speech-recognition` (MIT) | Full control, on-device mode | Needs the whole app | Last resort |
| Browser speech recognition | No app | Support differs by browser; audio may go to the browser maker† | Desktop extra only |

Option A alone does **not** meet the rule, because there is no separate edit box. It is only a stopgap if you accept that.

† General knowledge, not verified here.

## Recognising commands

Speech tools write sentences, not commands: "docker PS minus a" should become `docker ps -a`.

- A short, visible list of replacements: "dash" to `-`, "pipe" to `|`, "slash" to `/`.
- Hints for known names (hosts, apps, common commands), which `expo-speech-recognition` supports as `contextualStrings`.
- Turn off automatic capitals and curly quotes.
- No AI rewriting in the first version. If added later, both the original and the suggestion are shown.

**Privacy:** prefer on-device recognition. In `expo-speech-recognition` it is off by default, and Android needs a downloaded language. If it is not available, the app must ask before using an online service.

## Accepted when

- 100 dictated samples, including ones with "new line" and "enter", never run anything.
- Text with line breaks, escape codes and hidden characters arrives as one harmless line.
- Tested in bash, zsh, a root shell, tmux and an open `vim`, on a real iPhone and Android phone.

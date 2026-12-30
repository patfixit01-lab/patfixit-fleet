# Command center: a "Phone" tab

## Intent
The `patfixit` screen inside Fleet, for a phone: no terminal and no typing.

## Goals
- Per server: name, online, number of problems.
- Apps with what is broken first; a large Open link; Restart, Start and Logs.
- Back up, and open Termix where Fleet knows it.

## Non-goals
A shell inside Fleet. New server API. Stop, install or remove.

## Approaches
1. **A plain page on the existing API (picked):** links open with a tap, and Fleet's sign-in, roles and confirmations apply.
2. A terminal in the browser running `patfixit`: rejected, because Fleet deliberately opens no shell.

## Constraints
Public repository: no real addresses. Actions use the existing question dialog. Usable at 360 pixels wide.

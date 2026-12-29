# Updating the programs on your servers: a proposal

> **Not built yet.** This is phase 1 item 7. It needs the owner's decision first.

## Today

`Add server` puts a program on each server. It is updated only when someone runs `Add server` there again.

## The problem to decide

With control switched on, that program runs as root (on Windows, as SYSTEM). Today, whoever takes over Fleet can use only the [fixed list of actions](SECURITY-AND-OPERATIONS.md). If Fleet can send a new program, they could send any program, and have root on every server. A signature stops this only when the key is **not** on Fleet.

| Who signs | A taken-over Fleet can | Work for you |
|---|---|---|
| **A. You, with a key on your own computer** (recommended) | still only use the fixed list | make the key once, then one command for each release that changes the server programs |
| B. Fleet, with its own key | run anything as root on every server with control | none |

B is not what "signed" is meant to give, so this proposal is A.

## How A works

1. You make the key once, on your computer, not on the Fleet server. The public half goes into this repository. The private half never leaves your computer: keep a second copy offline, because without it servers have to be added again.
2. A release lists its server programs in one small file: a number, and the SHA-256 of each program. You sign that file.
3. A server gets the public key when it is added.
4. A new action on the fixed list, **Update the server program**, for admins, with a new one-time code, written in the audit log. The server checks the signature and every SHA-256 before it changes anything. It refuses a number that is not higher than what runs. It puts the old program back when the new one doesn't answer.
5. One approval: Fleet updates one server first. Only when that one answers, the others follow, one after the other. A failure stops the rest.

The signed number only grows. It is separate from Fleet's version, so a rollback of Fleet leaves the newer server programs in place, and they have to keep working with the older Fleet.

## Limits

- Every server connected today has to be added once more, to get the key.
- **Look only** servers can't be updated this way, because Fleet can't change anything there. Run `Add server` there again.
- A build of `main` without a signature offers no update.
- Losing the private key, or someone else getting it, means a new key and adding every server again.
- The sudo rules, the accounts and the SSH key stay as `Add server` made them.

## Item 6, moving Fleet to a new address

Each server accepts Fleet's SSH key from Fleet's address only. Before a move, the signed program gets one more fixed action that adds the new address next to the old one. The old one is removed after Fleet has reached the server from the new one. An address is data, not code, but a taken-over Fleet could use this action to move the servers to itself. That is worth accepting only because it already holds their keys; it gets its own approval and audit entry.

## The decision

Add to [DECISIONS.md](DECISIONS.md), once you agree:

> 33. **Adds to 19 and 25.** Fleet can update the program on a server with control. Only a program that the owner signed with a key that is not on Fleet, never an older one, one server first.

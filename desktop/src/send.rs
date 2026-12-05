//! A folder from one team machine straight to another, over the team's own network: the files do not come out through
//! Cloudflare and back. The app signs in to both machines as the person and has them set up a key for this one
//! transfer (hosts/exo: send-offer, send-accept, send-run, send-done): the second machine lets the first in to write
//! into one folder only, from its address only, until the key expires; both forget it when the transfer ends. Whoever
//! may sign in to both machines may send. The exo this app carries does the machines' part, so a machine whose host
//! tools are old still works.

use serde_json::Value;

const EXO: &str = include_str!("../../hosts/exo");
const DAY: u64 = 86_400;   // the longest a copy may run

fn sh_quote(s: &str) -> String { format!("'{}'", s.replace('\'', "'\\''")) }

/// One `exo send-*` step on a machine: its JSON answer, or its reason for refusing.
fn step(user: &str, tunnel: &str, args: &[&str], secs: u64) -> Result<Value, String> {
    let cmd = format!("python3 - {}", args.iter().map(|a| sh_quote(a)).collect::<Vec<_>>().join(" "));
    let (_, out) = crate::machines::on_machine(user, tunnel, &cmd, Some(EXO.as_bytes()), secs);
    let name = tunnel.split('.').next().unwrap_or(tunnel).trim_start_matches("ssh-");
    let j = out.lines().rev().find_map(|l| serde_json::from_str::<Value>(l).ok().filter(|j| j["ok"].is_boolean()))
        .ok_or_else(|| format!("{name}: {}", out.lines().filter(|l| !l.trim().is_empty()).last().unwrap_or("did not answer")))?;
    if j["ok"] == true { Ok(j) } else { Err(format!("{name}: {}", j["error"].as_str().unwrap_or("refused"))) }
}

/// The four steps. `from` and `to` are (account, tunnel).
pub fn send(from: (&str, &str), path: &str, to: (&str, &str), dest: &str, minutes: u32) -> Result<Value, String> {
    let text = |j: &Value, k: &str| j[k].as_str().map(str::to_string).ok_or_else(|| format!("the machine's answer had no {k}"));
    let o = step(from.0, from.1, &["send-offer"], 60)?;
    let id = text(&o, "id")?;
    let run = (|| {
        let b = step(to.0, to.1, &["send-accept", "--id", &id, "--pub", &text(&o, "pub")?, "--from", &text(&o, "address")?, "--dest", dest, "--minutes", &minutes.to_string()], 60)?;
        let there = format!("{}@{}", text(&b, "account")?, text(&b, "address")?);
        let mut r = step(from.0, from.1, &["send-run", path, "--id", &id, "--to", &there, "--hostkey", &text(&b, "hostkey")?], DAY)?;
        r["to"] = b["dest"].clone();
        Ok(r)
    })();
    // whatever happened, both forget the key; the sign-in through Cloudflare drops now and then, so once more before
    // giving up (a line left behind stops working when it expires, and the next send clears it)
    for (user, tunnel) in [from, to] {
        if step(user, tunnel, &["send-done", "--id", &id], 60).is_err() { let _ = step(user, tunnel, &["send-done", "--id", &id], 60); }
    }
    run
}

/// The Machines page's Send files: what arrived, as a sentence.
#[tauri::command(async)]
pub fn send_files(from_tunnel: String, from_user: String, path: String, to_tunnel: String, to_user: String, dest: String) -> Result<String, String> {
    let r = send((&from_user, &from_tunnel), path.trim(), (&to_user, &to_tunnel), dest.trim(), 60)?;
    Ok(format!("{} files, {} bytes arrived in {} and match", r["files"], r["bytes"], r["to"].as_str().unwrap_or(&dest)))
}

/// `aiwalk-setup --send [account@]MACHINE:PATH [account@]MACHINE:DEST [--minutes N]`: the answer as JSON.
pub fn cli(args: &[String]) -> i32 {
    let usage = "usage: aiwalk-setup --send [account@]MACHINE:PATH [account@]MACHINE:DEST [--minutes N]";
    let minutes = args.iter().position(|a| a == "--minutes").and_then(|i| args.get(i + 1)).and_then(|m| m.parse().ok()).unwrap_or(60);
    let (Some(a), Some(b)) = (args.first().and_then(|a| a.split_once(':')), args.get(1).and_then(|a| a.split_once(':'))) else { eprintln!("{usage}"); return 2 };
    let (from, to) = match (crate::machines::ready(a.0), crate::machines::ready(b.0)) { (Ok(f), Ok(t)) => (f, t), (Err(e), _) | (_, Err(e)) => { eprintln!("{e}"); return 255 } };
    match send((&from.0, &from.1), a.1, (&to.0, &to.1), b.1, minutes) {
        Ok(r) => { println!("{r}"); 0 }
        Err(e) => { eprintln!("{e}"); 1 }
    }
}

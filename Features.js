.pragma library
.import "Detect.js" as Detect
.import "Security.js" as Security
.import "BrowserIdentity.js" as BrowserIdentity

// Decode only text entities; decoded markup is never passed to a renderer.
function plain(text) {
  return String(text || "").replace(/<[^>]*>/g, " ").replace(/&#(x[0-9a-f]+|[0-9]+);/gi, function(_, n) {
    var code = n.charAt(0).toLowerCase() === "x" ? parseInt(n.slice(1), 16) : Number(n)
    return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : " "
  }).replace(/&(amp|lt|gt|quot|apos|nbsp);/g, function(_, n) {
    return {amp:"&",lt:"<",gt:">",quot:'"',apos:"'",nbsp:" "}[n]
  }).replace(/<[^>]*>/g, " ")
}
function messageBody(row) {
  var body = String(row.body || "")
  // A browser's leading origin identifies the sender, not an offered destination.
  if (BrowserIdentity.hostname(row)) body = body.replace(/^\s*<a\b[^>]*>[^<]*<\/a>\s*(?:<br\s*\/?>)?/i, "").replace(/^\s*(?:https?:\/\/[^\s<]+|[a-z0-9.-]+)\s*\n/i, "")
  return body
}
function offers(row) {
  var body = messageBody(row)
  var found = Detect.scan(plain(row.summary), plain(body))
  if (!found.link) {
    var anchor = /<a\b[^>]*href=["']([^"']+)["']/i.exec(body)
    if (anchor) {
      found.link = Security.safeHttpUrl(plain(anchor[1]))
      found.meeting = Detect.MEETING.test(Security.hostOf(found.link))
    }
  }
  return found
}
function redact(row, liveRevision) {
  var codes = Detect.codes(plain(String(row.summary || "") + " " + String(row.body || "")), true)
  var out = Object.assign({}, row)
  // The origin can push a code outside its keyword window in the stored body.
  if (codes.length || Detect.codes(plain(row.summary) + "\n" + plain(messageBody(row)), true).length) {
    // Metadata and image/command paths can repeat the secret: save a placeholder only.
    for (var key in out) if (typeof out[key] === "string") out[key] = ""
    out.summary = "Verification code"
    out.body = "Code hidden from history"
    out.actionsJson = "[]"
  }
  // Only the daemon's current revision can bind a persisted row, including a redacted one.
  if (liveRevision && row.actionRevision === liveRevision) out.actionRevision = liveRevision
  else delete out.actionRevision
  return out
}
function source(row) {
  var host = BrowserIdentity.hostname(row)
  return host ? "web:" + host : "app:" + String(row.app || "Unknown app").slice(0, 256)
}
function quietState(raw, now) {
  var result = {}
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return result
  var keys = Object.keys(raw), count = 0
  // Unknown and expired entries stay on disk and do not consume active slots.
  for (var i = 0; i < keys.length && count < 128; i++) {
    var key = keys[i], until = raw[key]
    if ((key === "*" || /^(app|web):.{1,256}$/.test(key)) && typeof until === "number" && isFinite(until) && until > now && until <= now + 86400000) {
      result[key] = until
      count++
    }
  }
  return result
}
function isSharing(properties) {
  return properties && properties["media.class"] === "Video/Source" && String(properties["media.name"] || "").indexOf("xdph-streaming-") === 0
}

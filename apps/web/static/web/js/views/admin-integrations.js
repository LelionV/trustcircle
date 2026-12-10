// Administration > Payments, SMS & email.
// Tabs: M-Pesa (Daraja sandbox and live), the other wallet providers (IntaSend, Pesapal, Paystack),
// SMS through TalkSasa, and the mail server used for verification codes and notifications.
// Secrets are write-only: the screen shows whether they are saved, never the values.

import { api } from "../api.js";
import { $, $$, formatDateTime, html, mount, toast } from "../ui.js";
import { busy, clearFieldErrors, errorBlock, field, loadingBlock, pageHead, showFieldErrors } from "./common.js";

const TITLE = "Payments, SMS & email";
const LEAD = "Connect M-Pesa, the other payment providers, the SMS account and the mail server. Keys are stored encrypted and never shown again.";
const TABS = [["mpesa", "M-Pesa"], ["providers", "Other providers"], ["sms", "SMS"], ["email", "Email"]];
const ENVIRONMENTS = { SANDBOX: "Test (sandbox)", LIVE: "Live" };

const onOff = (on) => (on ? html`<span class="tag tag--ok">On</span>` : html`<span class="tag">Off</span>`);
const yesNo = (value) => html`<select name="is_enabled">
  <option value="true" ${value ? "selected" : ""}>On</option>
  <option value="false" ${value ? "" : "selected"}>Off</option>
</select>`;
const secretInput = (name, isSet, placeholder) => html`<input name="${name}" type="password" autocomplete="new-password"
  placeholder="${isSet ? "Saved. Leave blank to keep it." : placeholder}">`;
const options = (map, current) => Object.entries(map).map(([k, l]) =>
  html`<option value="${k}" ${k === current ? "selected" : ""}>${l}</option>`);

export async function adminIntegrationsView(el, ctx) {
  const tab = TABS.some(([k]) => k === ctx.query.get("tab")) ? ctx.query.get("tab") : "mpesa";
  mount(el, html`${pageHead(TITLE, LEAD)}${loadingBlock()}`);
  let data;
  try {
    data = await api.get("admin/integrations/");
  } catch (err) {
    mount(el, html`${pageHead(TITLE)}${errorBlock(err)}`);
    return;
  }
  mount(el, html`
    ${pageHead(TITLE, LEAD)}
    <nav class="tabs" aria-label="Integrations">${TABS.map(([k, l]) => html`<a class="tabs__tab" href="#/admin/integrations?tab=${k}" ${k === tab ? html`aria-current="page"` : ""}>${l}</a>`)}</nav>
    <div id="integrations-body"></div>`);
  const body = $("#integrations-body", el);
  ({ mpesa: mpesaTab, providers: providersTab, sms: smsTab, email: emailTab })[tab](body, data, ctx);
}

/** PUT a settings form; field errors go under their inputs, anything else above the button. */
async function save(form, path, body, ctx, message = "Saved") {
  clearFieldErrors(form);
  const err = form.querySelector("[data-error]");
  err.textContent = "";
  try {
    await busy(form.querySelector("button[type=submit]"), "Saving…", () => api.put(path, body));
    toast(message, "ok");
    ctx.rerender();
  } catch (e) {
    if (!showFieldErrors(form, e)) err.textContent = e.message;
  }
}

/** Run a test action and report the outcome in the form's status line. */
async function runTest(form, button, label, action) {
  const status = form.querySelector("[data-status]");
  status.textContent = "";
  status.className = "small";
  try {
    const res = await busy(button, label, action);
    status.textContent = res.message;
    status.className = "small ok-text";
  } catch (e) {
    status.textContent = e.fieldError?.(Object.keys(e.details || {})[0]) || e.message;
    status.className = "small bad-text";
  }
}

// --- M-Pesa ---------------------------------------------------------------------

const MODE_TEXT = {
  OFF: ["Off", "Customers can't pay or withdraw by M-Pesa."],
  SANDBOX: ["Sandbox", "Uses Safaricom's test system. No real money moves; use Daraja's test numbers."],
  LIVE: ["Live", "Real money. Customers pay to your Paybill or till and withdrawals leave your B2C account."],
};

function mpesaTab(host, data, ctx) {
  const m = data.mpesa;
  const byEnv = Object.fromEntries(m.environments.map((e) => [e.environment, e]));
  const modeTag = m.mode === "LIVE" ? html`<span class="tag tag--ok">Live</span>`
    : m.mode === "SANDBOX" ? html`<span class="tag tag--info">Sandbox</span>` : html`<span class="tag">Off</span>`;
  const fallback = m.env_fallback && m.mode === "OFF"
    ? html`<p class="notice">M-Pesa is currently running from the server's <code>.env</code> settings (${m.env_fallback.environment}, shortcode ${m.env_fallback.shortcode}). Choose Sandbox or Live here to use the settings below instead.</p>` : "";

  mount(host, html`<div class="stack">
    <section class="panel" aria-labelledby="mpesa-title">
      <h2 id="mpesa-title">M-Pesa (Safaricom Daraja) ${modeTag}</h2>
      <p class="panel__text">Deposits arrive by STK push (a payment prompt on the customer's phone) and withdrawals are paid by B2C. Keep sandbox and live credentials below and switch between them here. Payments already in progress still complete after you switch.</p>
      ${fallback}
      <form id="mpesa-mode-form" class="form" novalidate>
        <fieldset class="choices">
          <legend>Use</legend>
          ${["OFF", "SANDBOX", "LIVE"].map((k) => {
            const env = byEnv[k];
            const blocked = !env || !env.problems.length ? ""
              : env.saved ? html` <span class="bad-text">Not ready: ${env.problems.join(", ")}.</span>`
                : html` <span class="bad-text">Not set up yet: fill in the ${k.toLowerCase()} credentials below.</span>`;
            const label = k === "OFF" && m.env_fallback ? "Off here (the .env settings apply)" : MODE_TEXT[k][0];
            return html`<label class="choice"><input type="radio" name="mode" value="${k}" ${k === m.mode ? "checked" : ""}>
              <span><strong>${label}</strong><small>${MODE_TEXT[k][1]}${blocked}</small></span></label>`;
          })}
        </fieldset>
        <p class="form__error" data-error></p>
        <div><button class="btn" type="submit">Save</button></div>
      </form>
    </section>
    ${m.environments.map(mpesaPanel)}
  </div>`);

  const modeForm = $("#mpesa-mode-form", host);
  modeForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const mode = modeForm.querySelector("input[name=mode]:checked")?.value || "OFF";
    if (mode === "LIVE" && m.mode !== "LIVE"
      && !window.confirm("Switch M-Pesa to live? From now on customers pay and withdraw real money.")) return;
    save(modeForm, "admin/integrations/mpesa/", { mode }, ctx,
      mode === "OFF" ? "M-Pesa switched off" : `M-Pesa now uses the ${mode.toLowerCase()} settings`);
  });

  $$("[data-mpesa-form]", host).forEach((form) => {
    const env = form.dataset.mpesaForm;
    const till = form.querySelector("[data-till]");
    form.account_type.addEventListener("change", () => { till.hidden = form.account_type.value !== "TILL"; });
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const body = {};
      ["account_type", "shortcode", "till_number", "consumer_key", "callback_base_url", "b2c_shortcode", "b2c_initiator"]
        .forEach((name) => { body[name] = form[name].value.trim(); });
      ["consumer_secret", "passkey", "b2c_security_credential"].forEach((name) => {
        if (form[name].value.trim()) body[name] = form[name].value.trim();
      });
      save(form, `admin/integrations/mpesa/${env.toLowerCase()}/`, body, ctx, `${ENVIRONMENTS[env]} settings saved`);
    });
  });

  $$("[data-mpesa-test]", host).forEach((form) => {
    const env = form.dataset.mpesaTest;
    form.querySelector("[data-check-keys]").addEventListener("click", (ev) =>
      runTest(form, ev.currentTarget, "Checking…", () => api.post(`admin/integrations/mpesa/${env.toLowerCase()}/test/`, {})));
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const phone = form.phone.value.trim();
      if (!phone) { form.phone.focus(); return; }
      if (env === "LIVE" && !window.confirm(`Send a real KES 1 payment prompt to ${phone}?`)) return;
      runTest(form, form.querySelector("button[type=submit]"), "Sending…",
        () => api.post(`admin/integrations/mpesa/${env.toLowerCase()}/test/`, { phone }));
    });
  });
}

function mpesaPanel(e) {
  const live = e.environment === "LIVE";
  const status = e.is_active ? html`<span class="tag tag--ok">In use</span>`
    : e.saved && !e.problems.length ? html`<span class="tag tag--info">Ready</span>`
      : e.saved ? html`<span class="tag tag--warn">Incomplete</span>` : html`<span class="tag">Not set up</span>`;
  const missing = e.saved && e.problems.length ? html`<p class="notice notice--warn">Still needed before it can be used: ${e.problems.join("; ")}.</p>` : "";
  const payouts = e.saved && !e.problems.length && e.payout_missing.length
    ? html`<p class="notice">Deposits will work. Withdrawals need ${e.payout_missing.join(", ")} (see "Withdrawals" below).</p>` : "";
  const b2cOpen = e.b2c_shortcode || e.b2c_initiator || e.b2c_security_credential_set;
  return html`<section class="panel" aria-labelledby="mpesa-${e.environment}">
    <h2 id="mpesa-${e.environment}">${live ? "Live credentials" : "Sandbox credentials"} ${status}</h2>
    <p class="panel__text">${live
      ? "From your production app on the Daraja portal (developer.safaricom.co.ke), after Safaricom has taken your Paybill or till live."
      : "From a sandbox app on the Daraja portal (developer.safaricom.co.ke). Daraja's test Paybill is 174379; its passkey is on the M-Pesa Express simulator page."}
      ${e.updated_at && e.saved ? html` Last saved ${formatDateTime(e.updated_at)}.` : ""}</p>
    ${missing}${payouts}
    <form class="form" data-mpesa-form="${e.environment}" novalidate>
      <div class="form__row">
        ${field("account_type", "Account type", html`<select name="account_type">${options({ PAYBILL: "Paybill", TILL: "Buy Goods (till number)" }, e.account_type)}</select>`)}
        ${field("shortcode", "Business shortcode", html`<input name="shortcode" inputmode="numeric" value="${e.shortcode}" placeholder="${live ? "e.g. 4012345" : "174379"}">`,
          "The Paybill number. For a till, the store (head office) number Daraja shows.")}
      </div>
      <div data-till ${e.account_type === "TILL" ? "" : "hidden"}>
        ${field("till_number", "Till number", html`<input name="till_number" inputmode="numeric" value="${e.till_number}">`, "The till customers pay into.")}
      </div>
      <div class="form__row">
        ${field("consumer_key", "Consumer key", html`<input name="consumer_key" value="${e.consumer_key}" autocomplete="off">`)}
        ${field("consumer_secret", "Consumer secret", secretInput("consumer_secret", e.consumer_secret_set, "Paste the consumer secret"))}
      </div>
      ${field("passkey", "Passkey (Lipa na M-Pesa Online)", secretInput("passkey", e.passkey_set, "Paste the passkey"),
        live ? "Safaricom emails it when your shortcode goes live on M-Pesa Express." : "")}
      ${field("callback_base_url", "Public address of this server", html`<input name="callback_base_url" value="${e.callback_base_url}" placeholder="https://trustcircle.co.ke">`,
        "Where Safaricom sends payment results. HTTPS on live. Safaricom rejects addresses containing words like \"mpesa\" or \"safaricom\".")}
      ${e.callback_urls ? html`<p class="small muted">Results arrive at <code>${e.callback_urls.payments}</code> and <code>${e.callback_urls.payouts}</code>, with a secret token added automatically. Nothing to register on Daraja.</p>` : ""}
      <details ${b2cOpen ? "open" : ""}>
        <summary>Withdrawals (B2C)</summary>
        <div class="form">
          <div class="form__row">
            ${field("b2c_shortcode", "B2C shortcode", html`<input name="b2c_shortcode" inputmode="numeric" value="${e.b2c_shortcode}" placeholder="${live ? "" : "600000"}">`,
              "The shortcode money is paid out from.")}
            ${field("b2c_initiator", "Initiator name", html`<input name="b2c_initiator" value="${e.b2c_initiator}" autocomplete="off" placeholder="${live ? "" : "testapi"}">`,
              "The API operator username created on the M-Pesa org portal.")}
          </div>
          ${field("b2c_security_credential", "Security credential", secretInput("b2c_security_credential", e.b2c_security_credential_set, "Paste the encrypted credential"),
            `The initiator's password encrypted with Safaricom's ${live ? "production" : "sandbox"} certificate. Generate it on the Daraja portal.`)}
        </div>
      </details>
      <p class="form__error" data-error></p>
      <div><button class="btn" type="submit">Save ${live ? "live" : "sandbox"} settings</button></div>
    </form>
    <form class="form form--tool" data-mpesa-test="${e.environment}" novalidate>
      <h3>Test these settings</h3>
      <p class="small muted">Works before you switch them on. "Check keys" only asks Safaricom for an access token.
        A test prompt asks the phone to pay KES 1${live ? ", which is real money paid into your account" : ""}.</p>
      <div class="form__row">
        ${field("phone", "Phone for a test prompt", html`<input name="phone" inputmode="tel" placeholder="0712 345 678">`)}
        <div class="field"><span>&nbsp;</span><div>
          <button class="btn btn--quiet" type="button" data-check-keys>Check keys</button>
          <button class="btn btn--quiet" type="submit">Send KES 1 prompt</button>
        </div></div>
      </div>
      <p class="small" data-status role="status"></p>
    </form>
  </section>`;
}

// --- Other providers -----------------------------------------------------------------

function providersTab(host, data, ctx) {
  mount(host, html`<div class="stack">
    <p class="notice">For M-Pesa straight from Safaricom (Daraja), use the M-Pesa tab. These providers collect deposits through their own checkout or STK push.</p>
    ${data.gateways.map(gatewayPanel)}
  </div>`);
  $$("[data-gateway-form]", host).forEach((form) => form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const body = {
      is_enabled: form.is_enabled.value === "true",
      environment: form.environment.value,
      public_key: form.public_key.value.trim(),
      callback_base_url: form.callback_base_url.value.trim(),
    };
    if (form.secret_key.value.trim()) body.secret_key = form.secret_key.value.trim();
    if (form.webhook_secret && form.webhook_secret.value.trim()) body.webhook_secret = form.webhook_secret.value.trim();
    save(form, `admin/integrations/gateways/${form.dataset.gatewayForm}/`, body, ctx);
  }));
}

function gatewayPanel(g) {
  const missing = g.problems.length && g.is_enabled ? html`<p class="notice">Still missing: ${g.problems.join(", ")}.</p>` : "";
  return html`<section class="panel" aria-labelledby="gw-${g.code}">
    <h2 id="gw-${g.code}">${g.label} ${onOff(g.is_enabled)}</h2>
    <p class="panel__text">${g.note}</p>
    ${missing}
    <form class="form" data-gateway-form="${g.code}" novalidate>
      <div class="form__row">
        ${field("is_enabled", "Members can pay with it", yesNo(g.is_enabled))}
        ${field("environment", "Environment", html`<select name="environment">${options(ENVIRONMENTS, g.environment)}</select>`,
          "Use Test while you check the setup. Money is only real on Live.")}
      </div>
      <div class="form__row">
        ${field("public_key", g.code === "PESAPAL" ? "Consumer key" : "Publishable key (optional)",
          html`<input name="public_key" value="${g.public_key}" autocomplete="off">`)}
        ${field("callback_base_url", "Public address of this server", html`<input name="callback_base_url" value="${g.callback_base_url}" placeholder="https://trustcircle.co.ke">`,
          "The address members' browsers and the provider use to reach this server. No trailing slash.")}
      </div>
      ${field("secret_key", g.code === "PESAPAL" ? "Consumer secret" : "Secret key", secretInput("secret_key", g.secret_set, "Paste the secret key"))}
      ${g.code === "INTASEND" ? field("webhook_secret", "Webhook challenge", secretInput("webhook_secret", g.webhook_secret_set, "Choose a challenge text"),
        "Enter the same text in IntaSend's webhook settings. Every callback must include it.") : ""}
      ${g.webhook_url ? html`<p class="small">Callback address to register with ${g.label}: <code>${g.webhook_url}</code></p>` : ""}
      <p class="form__error" data-error></p>
      <div><button class="btn" type="submit">Save ${g.label}</button></div>
    </form>
  </section>`;
}

// --- SMS (TalkSasa) -------------------------------------------------------------------------

function smsTab(host, data, ctx) {
  const s = data.sms;
  mount(host, html`<section class="panel" aria-labelledby="sms-title">
    <h2 id="sms-title">SMS through TalkSasa ${onOff(s.is_enabled)}</h2>
    <p class="panel__text">Used for phone verification codes and account messages. Use the API key from your TalkSasa account (Developers / API) and a sender ID TalkSasa has approved. While SMS is off, codes are only printed in the server log.</p>
    <form id="sms-form" class="form" novalidate>
      <div class="form__row">
        ${field("is_enabled", "Send SMS through TalkSasa", yesNo(s.is_enabled))}
        ${field("sender_id", "Sender ID", html`<input name="sender_id" maxlength="11" value="${s.sender_id}">`,
          "Up to 11 letters or numbers, exactly as TalkSasa approved it.")}
      </div>
      ${field("base_url", "API address", html`<input name="base_url" value="${s.base_url}">`,
        "Normally https://bulksms.talksasa.com/api/v3/ — change it only if TalkSasa gives you another.")}
      ${field("api_key", "API key", secretInput("api_key", s.api_key_set, "Paste the API key"))}
      <p class="form__error" data-error></p>
      <div><button class="btn" type="submit">Save SMS settings</button></div>
    </form>
    <form id="sms-check-form" class="form form--tool" novalidate>
      <h3>Check the connection</h3>
      <p class="small muted">Confirms TalkSasa accepts the saved API key. Sends nothing.</p>
      <div><button class="btn btn--quiet" type="submit">Check connection</button></div>
      <p class="small" data-status role="status"></p>
    </form>
    <form id="sms-test-form" class="form form--tool" novalidate>
      <h3>Send a test</h3>
      ${field("phones", "Numbers", html`<textarea name="phones" rows="2" placeholder="+254712345678, +254700000000"></textarea>`,
        "Up to 50 numbers, separated by commas or new lines. Works before SMS is switched on. Each message uses your TalkSasa credits.")}
      ${field("message", "Message", html`<textarea name="message" rows="2" maxlength="480">P2P Lend test message. You can ignore this.</textarea>`)}
      <p class="form__error" data-error></p>
      <div><button class="btn btn--quiet" type="submit">Send test</button></div>
    </form>
  </section>`);

  const smsForm = $("#sms-form", host);
  smsForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const body = {
      is_enabled: smsForm.is_enabled.value === "true",
      sender_id: smsForm.sender_id.value.trim(),
      base_url: smsForm.base_url.value.trim(),
    };
    if (smsForm.api_key.value.trim()) body.api_key = smsForm.api_key.value.trim();
    save(smsForm, "admin/integrations/sms/", body, ctx);
  });

  const checkForm = $("#sms-check-form", host);
  checkForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    runTest(checkForm, checkForm.querySelector("button"), "Checking…", async () => {
      const res = await api.post("admin/integrations/sms/check/", {});
      return { message: res.balance != null ? `Connected. TalkSasa balance: ${res.balance}.` : "Connected. TalkSasa accepted the API key." };
    });
  });

  const testForm = $("#sms-test-form", host);
  testForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const err = testForm.querySelector("[data-error]");
    err.textContent = "";
    const phones = testForm.phones.value.split(/[\s,]+/).map((p) => p.trim()).filter(Boolean);
    if (!phones.length) { testForm.phones.focus(); return; }
    try {
      const result = await busy(testForm.querySelector("button[type=submit]"), "Sending…", () =>
        api.post("admin/integrations/sms/test/", { phones, message: testForm.message.value.trim() }));
      const failed = result.failed.length;
      toast(`Sent ${result.sent}. ${failed} failed${failed ? `: ${result.failed[0].error}` : ""}.`, failed ? "info" : "ok");
    } catch (e) {
      err.textContent = e.message;
    }
  });
}

// --- Email (SMTP) -------------------------------------------------------------------------------

// Common providers. Filling one in only sets the server, port and security; the rest stays yours.
const MAIL_PRESETS = {
  gmail: { label: "Gmail or Google Workspace", host: "smtp.gmail.com", port: 587, security: "TLS",
    hint: "Use the full address as the username and a Google app password (needs 2-step verification), not your normal password." },
  microsoft: { label: "Microsoft 365 or Outlook", host: "smtp.office365.com", port: 587, security: "TLS",
    hint: "Use the full mailbox address as the username. SMTP sending (SMTP AUTH) must be allowed for the mailbox." },
  zoho: { label: "Zoho Mail", host: "smtp.zoho.com", port: 465, security: "SSL",
    hint: "Use the full address as the username. With 2-factor sign-in, create an application-specific password." },
  sendgrid: { label: "SendGrid", host: "smtp.sendgrid.net", port: 587, security: "TLS", username: "apikey",
    hint: "The username is literally \"apikey\"; the password is a SendGrid API key. The sender address must be verified in SendGrid." },
  mailgun: { label: "Mailgun", host: "smtp.mailgun.org", port: 587, security: "TLS",
    hint: "Use the SMTP login and password from your Mailgun domain settings." },
  cpanel: { label: "Your web host (cPanel mail)", host: "", port: 465, security: "SSL",
    hint: "The server is usually mail.<your domain>, e.g. mail.trustcircle.co.ke. Use the full mailbox address and its password." },
};
const SECURITY = { TLS: "STARTTLS (587)", SSL: "SSL/TLS (465)", NONE: "None (not recommended)" };

function emailTab(host, data, ctx) {
  const m = data.mail;
  const fallback = m.fallback === "console"
    ? "While this is off, emails (including verification codes) are only printed in the server log, not delivered."
    : `While this is off, emails go out through the server's own settings (${m.fallback}) from ${m.fallback_from}.`;
  const missing = m.problems.length && m.host ? html`<p class="notice notice--warn">Still needed: ${m.problems.join("; ")}.</p>` : "";
  mount(host, html`<section class="panel" aria-labelledby="mail-title">
    <h2 id="mail-title">Email ${onOff(m.is_enabled)}</h2>
    <p class="panel__text">The mail server that sends email verification codes and notification emails. ${fallback}</p>
    ${missing}
    <form id="mail-form" class="form" novalidate>
      <div class="form__row">
        ${field("is_enabled", "Send email through this server", yesNo(m.is_enabled))}
        ${field("preset", "Fill in for", html`<select name="preset"><option value="">Choose a provider…</option>
          ${Object.entries(MAIL_PRESETS).map(([k, p]) => html`<option value="${k}">${p.label}</option>`)}</select>`,
          "Optional. Sets the server, port and security for you.")}
      </div>
      <p class="small muted" data-preset-hint hidden></p>
      <div class="form__row">
        ${field("host", "SMTP server", html`<input name="host" value="${m.host}" placeholder="smtp.example.com" autocomplete="off">`)}
        <div class="form__row">
          ${field("port", "Port", html`<input name="port" inputmode="numeric" value="${m.port}">`)}
          ${field("security", "Security", html`<select name="security">${options(SECURITY, m.security)}</select>`)}
        </div>
      </div>
      <div class="form__row">
        ${field("username", "Username", html`<input name="username" value="${m.username}" autocomplete="off">`,
          "Usually the full email address. Leave empty if the server doesn't ask for a login.")}
        ${field("password", "Password", secretInput("password", m.password_set, "The mailbox or app password"))}
      </div>
      ${m.password_set ? html`<label class="check"><input type="checkbox" name="clear_password"> <span>Remove the saved password</span></label>` : ""}
      <div class="form__row">
        ${field("from_email", "Send from (address)", html`<input name="from_email" type="email" value="${m.from_email}" placeholder="no-reply@trustcircle.co.ke">`,
          "Most servers only accept an address the login is allowed to send as.")}
        ${field("from_name", "Send from (name)", html`<input name="from_name" maxlength="100" value="${m.from_name}" placeholder="TrustCircle">`)}
      </div>
      ${field("reply_to", "Replies go to (optional)", html`<input name="reply_to" type="email" value="${m.reply_to}" placeholder="support@trustcircle.co.ke">`)}
      <label class="check"><input type="checkbox" name="notification_emails" ${m.notification_emails ? "checked" : ""}>
        <span>Also email copies of important notifications (deposits, withdrawals, loan updates, defaults)</span></label>
      <p class="form__error" data-error></p>
      <div><button class="btn" type="submit">Save email settings</button></div>
    </form>
    <form id="mail-test-form" class="form form--tool" novalidate>
      <h3>Send a test email</h3>
      <p class="small muted">Uses the saved settings, so save first. Works before email is switched on.</p>
      <div class="form__row">
        ${field("to", "Send to", html`<input name="to" type="email" placeholder="you@example.com">`)}
        <div class="field"><span>&nbsp;</span><div><button class="btn btn--quiet" type="submit">Send test email</button></div></div>
      </div>
      <p class="small" data-status role="status"></p>
    </form>
  </section>`);

  const form = $("#mail-form", host);
  const hint = form.querySelector("[data-preset-hint]");
  form.preset.addEventListener("change", () => {
    const p = MAIL_PRESETS[form.preset.value];
    hint.textContent = p ? p.hint : "";
    hint.hidden = !p;
    if (!p) return;
    form.host.value = p.host;
    form.port.value = p.port;
    form.security.value = p.security;
    if (p.username) form.username.value = p.username;
    (p.host ? form.username : form.host).focus();
  });
  // Keep the usual port in step when only the security setting changes.
  form.security.addEventListener("change", () => {
    if (form.security.value === "SSL" && form.port.value === "587") form.port.value = "465";
    if (form.security.value === "TLS" && form.port.value === "465") form.port.value = "587";
  });
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const body = {
      is_enabled: form.is_enabled.value === "true",
      host: form.host.value.trim(),
      port: Number(form.port.value.trim()) || form.port.value.trim(),
      security: form.security.value,
      username: form.username.value.trim(),
      from_email: form.from_email.value.trim(),
      from_name: form.from_name.value.trim(),
      reply_to: form.reply_to.value.trim(),
      notification_emails: form.notification_emails.checked,
    };
    if (form.password.value) body.password = form.password.value;
    if (form.clear_password?.checked) body.clear_password = true;
    save(form, "admin/integrations/mail/", body, ctx, "Email settings saved");
  });

  const testForm = $("#mail-test-form", host);
  testForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const to = testForm.to.value.trim();
    if (!to) { testForm.to.focus(); return; }
    runTest(testForm, testForm.querySelector("button[type=submit]"), "Sending…",
      () => api.post("admin/integrations/mail/test/", { to }));
  });
}

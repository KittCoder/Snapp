const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const { join } = require("node:path");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../app.js"), "utf8");
const helpers = source.slice(source.indexOf("function normalizeUsername("), source.indexOf("function getDisplayUsername("));
const submit = source.slice(source.indexOf("async function submitAccountCredentials("), source.indexOf('signInForm.addEventListener("submit"'));

function setup(login, create) {
  const buttons = [{}, {}];
  const form = index => ({ querySelector: () => buttons[index], reset() {} });
  const statuses = [];
  const context = vm.createContext({
    crypto: webcrypto, TextEncoder, USERNAME_EMAIL_DOMAIN: "snapp.local",
    supabaseClient: { auth: { signInWithPassword: login, signUp: create } },
    authSubmitting: false, authLandingPending: false,
    signInForm: form(0), signUpForm: form(1),
    showAuthMode() {}, t: key => key, setAuthStatus: (...status) => statuses.push(status),
  });
  vm.runInContext(helpers + submit, context);
  return { context, statuses, buttons, submit: (username, password, target = context.signInForm) =>
    context.submitAccountCredentials({ preventDefault() {}, target }, { value: username, focus() {} }, { value: password, focus() {} }) };
}

const invalid = { error: { code: "invalid_credentials" } };
const session = { data: { user: { id: "user-id" }, session: {} } };

test("legacy usernames keep their address and email-like usernames get stable private aliases", async () => {
  const { context } = setup();
  const legacy = context.normalizeUsername("  Alice.Test  ");
  assert.equal(await context.usernameToEmail(legacy), "alice.test@snapp.local");
  assert.equal(context.getUsernameError("@alice"), "");
  const email = context.normalizeUsername("Alice+Meals@Example.com");
  assert.equal(context.getUsernameError(email), "");
  const alias = await context.usernameToEmail(email);
  assert.match(alias, /^u-[a-f0-9]{62}@snapp\.local$/);
  assert.notEqual(alias, await context.usernameToEmail("alice+meal@example.com"));
});

test("Create account signs into an existing account using its current password", async () => {
  const flow = setup(async () => session, () => assert.fail("unexpected signup"));
  await flow.submit("existing-user", "password", flow.context.signUpForm);
  assert.deepEqual(flow.statuses.at(-1), ["copy.signed.in.aeca5e", "success"]);
});

test("Sign in creates an available username with the submitted password", async () => {
  let attemptedEmail;
  const flow = setup(async ({ email }) => { attemptedEmail = email; return invalid; }, async input => {
    assert.equal(input.email, attemptedEmail);
    assert.equal(input.password, "example-password");
    assert.equal(input.options.data.username, "alice@example.com");
    return session;
  });
  await flow.submit("Alice@example.com", "example-password");
  assert.deepEqual(flow.statuses.at(-1), ["copy.account.created.you.are.signed.in", "success"]);
});

test("duplicate signup cannot sign in with the wrong password", async () => {
  const flow = setup(async () => invalid, async () => ({ data: { user: { identities: [] }, session: null } }));
  await flow.submit("existing-user", "wrong-password");
  assert.deepEqual(flow.statuses.at(-1), ["security.signInFailed", "error"]);
  assert.equal(flow.context.authLandingPending, false);
  assert.ok(flow.buttons.every(button => !button.disabled));
});

test("network and confirmation errors never trigger signup", async () => {
  for (const login of [async () => { throw new Error("offline"); }, async () => ({ error: { code: "email_not_confirmed" } })]) {
    const flow = setup(login, () => assert.fail("unexpected signup"));
    await flow.submit("existing-user", "example-password");
    assert.equal(flow.statuses.at(-1)[1], "error");
    assert.ok(flow.buttons.every(button => !button.disabled));
  }
});

test("short passwords can sign into a legacy account but cannot create a new account", async () => {
  let signedIn = false;
  const flow = setup(async () => signedIn ? session : invalid, () => assert.fail("unexpected signup"));
  await flow.submit("legacy-user", "short");
  assert.deepEqual(flow.statuses.at(-1), ["auth.passwordRequirements", "error"]);
  signedIn = true;
  await flow.submit("legacy-user", "short");
  assert.deepEqual(flow.statuses.at(-1), ["copy.signed.in.aeca5e", "success"]);
});

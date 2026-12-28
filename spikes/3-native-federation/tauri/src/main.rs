// Opens the shell in a window. The server address and the CSP come from environment
// variables, so one build can test several policies.
#![windows_subsystem = "windows"]
use tauri::utils::config::{Csp, DisabledCspModificationKind};

// Collects CSP violations from the start, and reports them even if the shell never runs.
const SETUP: &str = r#"
  window.violations = [];
  document.addEventListener('securitypolicyviolation', (e) =>
    window.violations.push(`${e.effectiveDirective}: ${e.blockedURI} ${e.sample}`.trim()));
  window.report = async (body) => {
    clearTimeout(window.reportTimer);
    const csp = (await fetch('/')).headers.get('content-security-policy');
    await fetch(window.__SERVER__ + '/report', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ ...body, csp, violations: [...new Set(window.violations)] }) });
  };
  window.reportTimer = setTimeout(() => window.report({ fatal: 'the shell did not start' }), 10000);
"#;

fn main() {
    let server = std::env::var("SPIKE_SERVER").expect("SPIKE_SERVER");
    let mut context = tauri::generate_context!();
    let security = &mut context.config_mut().app.security;
    security.csp = std::env::var("SPIKE_CSP").ok().map(Csp::Policy);
    if let Ok(keys) = std::env::var("SPIKE_KEEP") {
        // Directives Tauri must leave alone (it adds its own nonces and hashes to the others).
        security.dangerous_disable_asset_csp_modification =
            DisabledCspModificationKind::List(keys.split(',').map(String::from).collect());
    }
    tauri::Builder::default()
        .setup(move |app| {
            tauri::WebviewWindowBuilder::new(app, "main", tauri::WebviewUrl::default())
                .title("Spike 3")
                .initialization_script(format!("window.__SERVER__ = {}; {SETUP}", serde_json::to_string(&server)?))
                .build()?;
            Ok(())
        })
        .run(context)
        .expect("tauri failed");
}

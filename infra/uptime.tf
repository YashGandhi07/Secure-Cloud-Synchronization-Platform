# Watches the server from outside it, and emails when it needs attention: a scheduled request from Azure Logic Apps, and an
# alert when that request fails. Every 30 minutes makes 2,976 actions in a 31-day month; the first 4,000 are free, and so
# are the first 10 alert rules and 1,000 emails. It shares the subscription with the server: if that is switched off, so is this.
resource "azurerm_logic_app_workflow" "uptime" {
  count               = var.uptime_monitor ? 1 : 0
  name                = "logic-${local.name}-uptime"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_logic_app_trigger_recurrence" "uptime" {
  count        = var.uptime_monitor ? 1 : 0
  name         = "every-half-hour"
  logic_app_id = azurerm_logic_app_workflow.uptime[0].id
  frequency    = "Minute"
  interval     = 30
}

resource "azurerm_logic_app_action_custom" "uptime" {
  count        = var.uptime_monitor ? 1 : 0
  name         = "ask"
  logic_app_id = azurerm_logic_app_workflow.uptime[0].id
  body = jsonencode({
    type     = "Http"
    inputs   = { method = "GET", uri = "https://${azurerm_public_ip.gateway.fqdn}/v1/uptime", retryPolicy = { type = "fixed", count = 2, interval = "PT1M" } }
    runAfter = {}
  })
}

resource "azurerm_monitor_action_group" "owner" {
  count               = var.uptime_monitor ? 1 : 0
  name                = "ag-${local.name}-owner"
  resource_group_name = azurerm_resource_group.main.name
  short_name          = "pcloud"
  email_receiver {
    name          = "owner"
    email_address = var.alert_email
  }
}

resource "azurerm_monitor_metric_alert" "uptime" {
  count               = var.uptime_monitor ? 1 : 0
  name                = "PersonalCloud needs attention"
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [azurerm_logic_app_workflow.uptime[0].id]
  description         = "The server didn't answer, or /v1/uptime reported a stopped monitor or a critical incident. See docs/OPERATIONS.md."
  severity            = 1
  frequency           = "PT5M"
  window_size         = "PT1H" # longer than the interval, so the alert closes only after good runs
  criteria {
    metric_namespace = "Microsoft.Logic/workflows"
    metric_name      = "RunsFailed"
    aggregation      = "Total"
    operator         = "GreaterThan"
    threshold        = 0
  }
  action { action_group_id = azurerm_monitor_action_group.owner[0].id }
}

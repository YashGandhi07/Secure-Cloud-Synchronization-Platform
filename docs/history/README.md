# The Azure version, December 2026

PersonalCloud first ran on one Azure virtual machine with its own API server, PostgreSQL and gateway. It was moved to Supabase on 26 December 2026 so that it can keep running without cost after a student credit ends. These files are kept as a record of what was built, measured and learned there. They don't describe the running system.

- [Completion report](AZURE_COMPLETION_REPORT.md): what was verified on Azure
- [Plan and costs](AZURE_PLAN.md)
- [Operations](AZURE_OPERATIONS.md)

The Azure resources were deleted on 27 December 2026, after every table and file had been compared and all 47 old backups had been opened with the key kept outside Azure. The code is under the git tag `azure-final`. The deleted key vault can be recovered until 3 January 2027 and then disappears; it costs nothing.

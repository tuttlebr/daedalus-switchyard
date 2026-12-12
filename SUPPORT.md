# Getting help with Switchyard on Daedalus

Check the [provider configurations](README.md#provider-configurations)
and [offline tests](README.md#validate-and-test). Give the profile filename,
alias, protocol and whether streaming was requested. Note whether the issue
also occurs with a synthetic provider. Live checks can incur provider charges.

Search [existing issues](https://github.com/tuttlebr/daedalus-switchyard/issues) first.
For help, [open a question](https://github.com/tuttlebr/daedalus-switchyard/issues/new?template=question.yml)
with the revision, what you tried and where you got stuck. Use the
[issue chooser](https://github.com/tuttlebr/daedalus-switchyard/issues/new/choose) for bugs or proposals.
Leave out request bodies, authorization headers, provider keys and private
endpoints.
[Report vulnerabilities privately](SECURITY.md#report-a-vulnerability).

I maintain this project in my spare time. Replies and releases have no fixed
schedule. If you solve a problem, a short explanation on the issue helps the
next person. See [Contributing](CONTRIBUTING.md) to suggest a documentation fix.

## Accessibility

I want people to be able to use the documentation and tools with a keyboard,
screen reader or plain text display. I haven't verified every combination of
browser, terminal and assistive technology. [Report an accessibility barrier](https://github.com/tuttlebr/daedalus-switchyard/issues/new?template=accessibility.yml)
or open a blank issue if the form itself gets in the way. Describe the task
and what blocked it. You can suggest a design or workaround at any stage.
You don't need to disclose a disability or provide a recording.

Use text examples of requests and responses. Check errors in a plain terminal
and name the affected setting without printing its secret value. Document
exit codes when a script distinguishes configuration errors from failed calls.

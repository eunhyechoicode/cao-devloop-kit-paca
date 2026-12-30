"""What a command says when it ends with a LeakFound or a GitHubError. Without any I/O. Library only."""


def leak_found_message(leak, path=None):
    """The words for a refused text: they name its file, or else its argument, which is called like the text."""
    if not path:
        return f"REFUSED leak_check in --{leak.text_name.replace('_', '-')}"
    return (f"REFUSED leak_check: {', '.join(leak.kinds)} in {path}\nhint: remove local paths, addresses, "
            f'tokens and e-mail addresses, then run the same command again')


def github_error_message(command, error):
    """The words for a GitHubError on the way of this command."""
    hint = ''
    if error.status in (401, 403):
        hint = '\nhint: check the App permissions in docs/github-app.md and that the App is installed on the repo'
    return f'FAILED {command}: {error}{hint}'

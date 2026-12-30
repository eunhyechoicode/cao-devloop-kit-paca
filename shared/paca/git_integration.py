"""The calls to Paca's Git integration, which shows a pull request in the "Pull requests" section of a task. What they
assume about Paca is 19 and 20 in shared/paca/api.py. Library only.
"""
GITHUB_HOST = 'github.com'      # Paca may have a repository of another host with the same path


def linked_repository_id(paca, repo):
    """The id that Paca gave to the GitHub repository `repo`, as owner/name, when it was linked in the project, or None
    when it is not linked. A PacaError with status 403 says that the role of the key lacks git:read."""
    for repository in paca._call('GET', '/git/repositories', data_type=list):
        if (repository['host'], repository['full_path'].lower()) == (GITHUB_HOST, repo.lower()):
            return repository['id']
    return None


def link_pull_request(paca, task_ref, repository_id, number):
    """Links a pull request of a linked repository to a task. One that is linked already stays as it is."""
    task_id = paca._task_id(task_ref, paca.task_prefix())
    paca._call('POST', f'/tasks/{task_id}/git/change-requests',
               {'repository_id': repository_id, 'number': str(number)}, data_type=None)

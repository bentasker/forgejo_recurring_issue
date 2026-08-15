# Forgejo Recurring Issue Creation

A small cronjob to periodically raise pre-defined Forgejo issues.

The aim of this script is to fill a gap in Forgejo's capabilities, by periodically raising issues for recurring tasks. (Adapted from the original [gitlab_recurring_issue](https://projects.bentasker.co.uk/gils_projects/project/utilities/gitlab_recurring_issue.html).)

Because Forgejo shares an API with Gitea, this should also work against Gitea instances.

---

### Pre-Requisites

You will need to create an Access Token for the script to use when creating issues (Settings → Applications → Manage Access Tokens).

The token's owner **must have write access** to the target repositories (needed to create issues, add labels and set assignees) - this means they must be part of the organisation which owns the repo or be explicitly added as a collaborator with Write access.

If the user does not have sufficient access, issues will still open but labels will not be set and issues will not be correctly assigned.


#### Required Token Scopes

The script needs the following scopes:

| Scope | Why |
|---|---|
| `read:user` | Startup authentication check against `/user` |
| `read:repository` | Verifies the target repo exists and reads its existing labels |
| `write:issue` | Creates the issue itself |
| `write:repository` | Required for **any** label handling: Forgejo treats both creating new labels and attaching existing ones to an issue as repository-write operations. Without this scope, labels are dropped silently by the issue-create endpoint. |


---

### Auth Configuration

You will need to provide your Forgejo URL and access token. This can be done in the YAML config file or via environment variable (if you're running on Kubernetes, the latter is preferred as it allows the token to be stored in a secret).

```sh
FORGEJO_SERVER="https://forgejo.example.com"
FORGEJO_TOKEN="<my token>"
```

If you wish to provide via YAML instead, add the following to your config file
```yaml
forgejo:
  url: "https://forgejo.example.com"
  token: "<my token>"
```

If neither is provided, the server defaults to `https://codeberg.org`.

---

## Tickets Configuration

Ticket templates consist of a few items

* Title to use (mandatory)
* Description to use (mandatory)
* Repository to create within, in `owner/repo` form (mandatory. key name `repo`, or the legacy alias `project` from the GitLab-flavoured version of this tool)
* Schedule (mandatory, see below)
* Labels to apply (optional)
* Issue assignee (optional, Forgejo username)

They should be placed under the `tickets` attribute in the config file


### Schedule

Tickets are created when a run aligns with the constraints provided within the `schedule` attribute.

There are a number of supported scheduling methodologies, but scheduling is currently entirely stateless, so it's not possible to specify "every n days"

---

#### Day & Month

It's possible to schedule a ticket to be created on a specific day of a month (using a short name or a month number):
```yaml
schedule:
  day: 4
  month: Sep
```

It's also possible to provide multiple days and/or months by seperating values with a forward slash
```yaml
schedule:
  day: 4/9/15/22
  month: Sep
```

or to run on the 2nd of February, March and September:
```yaml
schedule:
  day: 4
  month: 2/mar/Sep
```

---

#### Every scheduling

An `every` schedule can be used to simply provide a weekday
```yaml
schedule:
  every: Sat
```

Note: you can also provide an integer, where 0 is Monday and 6 is Sunday.

The `every` attribute also accepts the value `run` - if this is present, the ticket will be raised every time the script is invoked.

---

#### `n`th Day Scheduling

The script support `n`th day scheduling.

For example, to specify that a ticket should be raised on the 2nd Sunday of each month:
```yaml
schedule:
  nth:
    n: 2
    weekday: Sun
```

---

### Configuration Example

An example configuration might look like this
```yaml
forgejo:
  url: https://forgejo.example.com
tickets:
   - title: "Cook Roast Dinner"
     active: true
     repo: home/HOME
     schedule:
       nth:
        n: 2
        weekday: Sun
     description: "It's roast dinner sunday"
     assignee: btasker
     labels: ["task", "food"]
   - title: "File Tax Return"
     active: true
     due_in_days: 30
     repo: home/finances
     schedule:
       day: 1
       month: Sep
     description: "File return for the last financial year"
     assignee: btasker
     labels: ["task", "finances"]
   - title: "Check tyre pressures"
     active: true
     repo: home/vehicles
     schedule:
       every: Sunday
     description: "Check car type pressures"
     assignee: btasker
     labels: ["task", "car"]
```

The `due_in_days` attribute is optional, but when present is used to calculate the issue due date. The value is the number of days from the date the ticket is raised.

Labels that don't already exist in the target repository will be created automatically (with a placeholder colour) provided the token has repository write scope.

---

### Description Files

Although ticket descriptions can be set in YAML (via `description`), it may sometimes be desirable to provide descriptions that don't fit well into YAML.

The system is able to read descriptions from a file defined in `description_file` (if set, this will override `description`).

Files should be stored in the template directory (the location of this is set in env var `TEMPLATE_DIR`, which defaults to `/templates`) and **must** have the suffix `.template`.

For example to use `/templates/test.template` to populate a ticket description:

```yaml
   - title: "Check tyre pressures"
     active: true
     repo: home/vehicles
     schedule:
       every: Sunday
     description_file: test.template
     assignee: btasker
     labels: ["task", "car"]
```


---

### Invocation

The script is intended to be run from within a container:
```
docker run --rm \
-e FORGEJO_TOKEN="<my token>" \
-e FORGEJO_SERVER="https://forgejo.example.com" \
-v $PWD/examples/example_config.yml:/config.yml \
codeberg.org/bentasker/forgejo_recurring_issue:0.1.2
```

Note: if the config needs to be mounted elsewhere, the location can be provided in env var `CONFIG_FILE`

The environment variable `DRY_RUN` can be used to run without writing into Forgejo - this will simply print details for tickets who's schedule matches the run time.

The environment variable `FORCE` can be used to ignore schedule information: when set to `true` all configured tickets will be raised (or, output if `DRY_RUN` is also active).

---

### Run Scheduling

The script doesn't provide a means for running itself - you'll need to use `cron` or `CronJob` to invoke it once a day.

Within this repo, there's an [example Kubernetes CronJob definition](examples/kubernetes.yml).


Because the script is stateless, it doesn't know when you last ran it, so if you run it more than once a day you'll likely get duplicate tickets.


---

## License

Copyright (c) 2026 B Tasker
Released under [MIT License](https://www.bentasker.co.uk/pages/licenses/mit-license.html)

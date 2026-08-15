#!/usr/bin/env python3
#
# Process a configuration file providing ticket templates and schedules
# then, if necessary, raise tickets in Forgejo repositories
#
#
'''
Copyright (c) 2024 B Tasker

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the “Software”), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
'''

import os
import sys
import yaml
import requests

from datetime import datetime as dt
from datetime import date
from datetime import timedelta


def loadConfig(cfg_file):
    with open(cfg_file, 'r') as f:
        cfg = yaml.safe_load(f)

    return cfg


class ForgejoClient:
    ''' Minimal Forgejo (Gitea-compatible) API client for the operations
    this script needs: authentication check, repo lookup, label
    lookup/creation and issue creation.
    '''

    def __init__(self, url, token=None):
        self.url = url.rstrip('/')
        self.api_base = f"{self.url}/api/v1"
        self.session = requests.Session()
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if token:
            headers["Authorization"] = f"token {token}"
        self.session.headers.update(headers)
        self._label_cache = {}

    def auth_check(self):
        r = self.session.get(f"{self.api_base}/user")
        r.raise_for_status()
        return r.json()

    def repo_exists(self, repo):
        r = self.session.get(f"{self.api_base}/repos/{repo}")
        return r.status_code == 200

    def _fetch_labels(self, repo):
        labels = {}
        page = 1
        while True:
            r = self.session.get(
                f"{self.api_base}/repos/{repo}/labels",
                params={"page": page, "limit": 50},
            )
            r.raise_for_status()
            batch = r.json()
            if not batch:
                break
            for lab in batch:
                labels[lab['name']] = lab['id']
            if len(batch) < 50:
                break
            page += 1
        return labels

    def resolve_label_ids(self, repo, label_names):
        ''' Turn a list of label names into label IDs, creating any that
        don't already exist in the repository.
        '''
        if repo not in self._label_cache:
            self._label_cache[repo] = self._fetch_labels(repo)
        existing = self._label_cache[repo]

        ids = []
        for name in label_names:
            if name in existing:
                ids.append(existing[name])
                continue
            r = self.session.post(
                f"{self.api_base}/repos/{repo}/labels",
                json={"name": name, "color": "#cccccc"},
            )
            if r.status_code in (200, 201):
                lab = r.json()
                existing[name] = lab['id']
                ids.append(lab['id'])
            else:
                print(f"Warning: unable to create label '{name}' in {repo}: "
                      f"{r.status_code} {r.text}")
        return ids

    def create_issue(self, repo, payload):
        r = self.session.post(
            f"{self.api_base}/repos/{repo}/issues",
            json=payload,
        )
        r.raise_for_status()
        return r.json()

    def add_labels_to_issue(self, repo, issue_number, label_ids):
        return self.session.post(
            f"{self.api_base}/repos/{repo}/issues/{issue_number}/labels",
            json={"labels": label_ids},
        )

    def set_assignees(self, repo, issue_number, assignees):
        return self.session.patch(
            f"{self.api_base}/repos/{repo}/issues/{issue_number}",
            json={"assignees": assignees},
        )


def createTicket(ticket):
    ''' Create a Forgejo issue based on a provided dict
    '''

    if "title" not in ticket:
        print("Error, title must be provided")
        return False

    if "description" not in ticket and "description_file" not in ticket:
        print("Error, description must be provided")
        return False

    # `project` is accepted as an alias for `repo` so existing configs from
    # the GitLab-flavoured version of this tool can be reused unchanged.
    if "repo" not in ticket and "project" in ticket:
        ticket["repo"] = ticket["project"]

    if "repo" not in ticket or len(ticket['repo']) < 1:
        print(f"Error, Repo not provided for: {ticket['title']}")
        return False

    if "description_file" in ticket:
        # Load the file and set the description
        if not ticket["description_file"].endswith(".template"):
            ticket["description_file"] = f'{ticket["description_file"]}.template'

        ticket['description'] = loadDescription(ticket["description_file"])
        if not ticket['description']:
            print(f'Error, unable to load {ticket["description_file"]}')
            return False

    # Check we can access the repo
    if not fj.repo_exists(ticket['repo']):
        print(f"Error: invalid repo {ticket['repo']}")
        return False

    labels = CFG['labels'] if "labels" in CFG else []
    if "labels" in ticket:
        labels = labels + ticket["labels"]
    labels = list(set(labels))

    iss_dict = {
        'title': ticket['title'],
        'body': ticket['description'],
    }

    if "due_in_days" in ticket:
        due = date_matches["now"] + timedelta(ticket['due_in_days'])
        iss_dict["due_date"] = due.strftime("%Y-%m-%dT00:00:00Z")

    assignees = []
    if "assignee" in ticket and len(ticket['assignee']) > 0:
        assignees = [ticket['assignee']]

    if DRY_RUN:
        return dry_run_print(iss_dict, ticket, labels, assignees)

    # Resolve label names to IDs up-front (Forgejo takes IDs, not names).
    # Done before issue creation so we can bail early on unexpected errors,
    # but the labels themselves are attached in a separate call afterwards
    # so that a label problem cannot prevent the issue itself being raised.
    label_ids = fj.resolve_label_ids(ticket['repo'], labels) if labels else []

    # Create the issue
    issue = fj.create_issue(ticket['repo'], iss_dict)
    issue_number = issue.get('number')
    print(f"Created issue #{issue_number} in repo {ticket['repo']}: {ticket['title']}")

    if label_ids:
        r = fj.add_labels_to_issue(ticket['repo'], issue_number, label_ids)
        if r.status_code not in (200, 201):
            print(f"Warning: unable to attach labels to issue #{issue_number} "
                  f"in {ticket['repo']}: {r.status_code} {r.text}")

    # Setting assignees on someone else's behalf also requires repo write access;
    # do it in a separate PATCH so a permission failure is visible rather than
    # silently dropped by the create endpoint.
    if assignees:
        r = fj.set_assignees(ticket['repo'], issue_number, assignees)
        if r.status_code not in (200, 201):
            print(f"Warning: unable to set assignees on issue #{issue_number} "
                  f"in {ticket['repo']}: {r.status_code} {r.text}")
        else:
            # Success codes alone don't tell us whether or not the assignee was 
            # set. If the token/owner doesn't have write access to the repo 
            # Forgejo will silently skip setting assignee: we still get a 201 back
            # So, check the response body to see if the assignee is actually set
            applied = [u['login'].lower() for u in (r.json().get('assignees') or [])]
            missed = [a for a in assignees if a.lower() not in applied]
            if missed:
                print(f"Warning: Forgejo did not apply assignees {missed} to issue "
                      f"#{issue_number} in {ticket['repo']} - check that the token's "
                      "owner has write access to the repo")


def dry_run_print(iss_dict, ticket, labels, assignees):
    ''' Print out details of the ticket that we would have created
    '''

    print((
        "----\n"
        f'repo: {ticket["repo"]}\n'
        f'title: {iss_dict["title"]}\n'
        f'labels: {labels}\n'
        f'assignees: {assignees}\n'
        f'description: {iss_dict["body"]} \n'
        ))

    if "due_date" in iss_dict:
        print(f"Due date: {iss_dict['due_date']}")


def loadDescription(desc_file):
    ''' Attempt to load a description file from the template dir
    '''

    try:
        with open(os.path.join(TEMPLATE_DIR, f"{desc_file}"), 'r') as f:
            return f.read()
    except:
        return False


def shouldRun(ticket, date_matches):
    ''' Take a ticket dict and a dict of the current date
    in order to evaluate the ticket's schedule and identify
    whether it should run
    '''

    if "schedule" not in ticket:
        print("Error: ticket has no schedule")
        return False

    sched = ticket["schedule"]

    if "every" in ticket["schedule"]:
        every = sched["every"].lower()
        every_list = [every]

        if "/" in every:
            every_list = every.split("/")

        for e in every_list:
            # Check whether we match an every rule
            if e == "run":
                return True
            # Day of week
            elif e in date_matches["dayw_list"]:
                return True

    # We didn't match an every, so check for explicit date matches
    if "day" in sched:
        day = str(sched["day"]).lower()
        month = str(sched["month"]).lower() if "month" in sched else "*"

        day_list = [day]
        if "/" in day:
            day_list = day.split("/")

        # Check whether multiple months have been provided
        month_list = [month]
        if "/" in month:
            # Multiple months have been provided
            month_list = month.split("/")

        for d in day_list:
            for m in month_list:
                if d == date_matches["DoM"] and m in date_matches["month_list"]:
                        return True

    if "nth" in sched:
        if "weekday" not in sched["nth"] or "n" not in sched["nth"]:
            print("Error: nth requires both n and weekday")
            return False

        # Turn the weekday value into an integer
        dow = WEEK.index(sched["nth"]["weekday"].lower())

        # Calculate the first instance of that weekday
        n1 = first_dow(int(date_matches["Y"]), int(date_matches["M"]), dow)

        # Now we need to advance that to match `n`. Currently we already have the value
        # for n = 1, so subtract 1 from n and then multiply by 7 days
        days = (int(sched["nth"]["n"]) - 1) * 7

        target_date = n1 + timedelta(days=days)

        if date_matches["datestr"] == target_date.strftime("%Y-%m-%d"):
            return True

    # We didn't match anything
    return False


def first_dow(year, month, dow):
    ''' Calculate the date of the first x-day of the month
    where x is in the range 0 (mon) - 6 (sun)
    '''

    # Do we need to convert a name to an integer?
    if not isinstance(dow, int):
        dow = WEEK.index(dow.lower())

    # Get the date of the 1st day of that month
    d1 = dt(year, month, 1)

    # Work out what day the 1st fell on
    # and subtract that from the requested day
    # i.e. if the 1st was a tues and we requested
    # Weds we'll subtract 1 from 2
    off = dow - d1.weekday()

    # Check if the offset went negative
    if off < 0:
        # It did - so the first day of the
        # month occurred later in the week than
        # the requested day
        # bump forward a week
        off += 7

    # Add the offset to the start of the month
    d2 = d1 + timedelta(off)
    return d2


FORGEJO_SERVER = os.getenv("FORGEJO_SERVER", "https://codeberg.org")
TOKEN = os.getenv("FORGEJO_TOKEN", False)
CONFIG_FILE = os.getenv("CONFIG_FILE", "/config.yml")
TEMPLATE_DIR = os.getenv("TEMPLATE_DIR", "/templates")
DRY_RUN = (os.getenv("DRY_RUN", "false").lower() == "true")
FORCE_RUN = (os.getenv("FORCE", "false").lower() == "true")
CFG = loadConfig(CONFIG_FILE)
WEEK = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

if DRY_RUN:
    print("\n".join(["Dry Run Mode","==============",""]))

if FORCE_RUN:
    print("\n".join(["Warn: Force run enabled - schedules will be ignored",""]))

if "forgejo" in CFG:
    if "url" in CFG["forgejo"]:
        FORGEJO_SERVER = CFG["forgejo"]["url"]
    if "token" in CFG["forgejo"]:
        TOKEN = CFG["forgejo"]["token"]

fj = ForgejoClient(FORGEJO_SERVER, TOKEN if TOKEN else None)

if TOKEN:
    try:
        fj.auth_check()
    except Exception as e:
        print(f"Error, authentication failed: {e}")
        sys.exit(1)


if "tickets" not in CFG:
    print("Error, no ticket templates provided")
    sys.exit(1)



# Build time constraints for this run
now = dt.now()


date_matches = {
    "datestr" : now.strftime("%Y-%m-%d"),
    "Y" : now.strftime("%Y"),
    "M" : now.strftime("%m"),
    "DoW" : now.strftime("%a").lower(),
    "DoWd" : WEEK.index(now.strftime("%a").lower()), # 0 mon - 6 sun
    "DoM" : now.strftime("%-d"),
    "dayw_list" : [
        now.strftime("%a").lower(),
        WEEK.index(now.strftime("%a").lower())
        ],
    "month_list" : [
        now.strftime("%-m"),
        now.strftime("%b").lower(),
        "*"
        ],
    "now" : now
    }

if DRY_RUN:
    print(f"Calculated Dates: {date_matches}\n")

for ticket in CFG["tickets"]:
    if "active" in ticket and not ticket["active"]:
        # It's disabled, skip
        continue

    try:
        if FORCE_RUN or shouldRun(ticket, date_matches):
            createTicket(ticket)
        else:
            # Temporary: we won't print routinely
            print(f"Skipping {ticket}")
    except Exception as e:
        print(f"Error creating ticket: {e} ({ticket})")

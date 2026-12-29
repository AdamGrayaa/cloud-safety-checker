# Cloud safety checker

Finds security mistakes and wasted money in an Azure account, and draws the account as a building. Every resource group is a room. Everything set to let in strangers from the internet is an open door.

![The report: three open doors in a floor plan of a sample account](docs/report.png)

It runs 28 checks, explains each problem in plain words, and gives the command that fixes it.

## It only looks

- Every request to Azure is a `GET`, which can only read. There is no code here that changes or deletes anything, and [a test](tests/test_azure.py) keeps it that way.
- Your sign-in is sent to `management.azure.com` and nowhere else.
- The report stays on your machine. If it finds a password stored as plain text, it shows the name of the setting and never the password.
- When Azure refuses to show something, the report says "Couldn't check". It never counts as fine.

## Try it without Azure

    python3 check.py --demo

This makes `reports/sample.html` from a made-up account. You need Python 3.9 or newer and nothing else.

## Check your own account

Open [Azure Cloud Shell](https://shell.azure.com) and choose **Bash**. You are signed in there already. Get this repository, then:

    python3 check.py
    download reports/report.html

Fix something and run it again: the report shows what was fixed since last time.

| Option | What it does |
| --- | --- |
| `--subscription NAME` | Chooses the subscription, if you have more than one |
| `--currency USD` | Shows prices in another currency |
| `--fail-on today` | Ends with an error if something urgent is found, for use in automation |

The Reader role on the subscription is enough.

## What it checks

| Area | Problems it finds |
| --- | --- |
| Files | Public containers, plain HTTP, outdated encryption, master keys |
| Network | SSH, Remote Desktop and database ports open to the internet |
| Databases | SQL, PostgreSQL and MySQL servers that let in everyone, or every Azure customer, and Cosmos DB accounts that work with master keys |
| Apps | Sites without HTTPS, passwords in plain settings, shared registry passwords, public images |
| Secrets | Key vaults that can be wiped for good or reached from anywhere |
| Access | Too many owners, apps that control the whole subscription, machines with password sign-in |
| Money | Unused disks, addresses, gateways and hosting plans, machines that are off but still charged, apps that never sleep, old snapshots, no budget |

Prices come from [Microsoft's public price list](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices). They are before discounts and free allowances.

## Practise on real mistakes

`lab/` is a small Azure setup with mistakes on purpose, written in Terraform. By default it creates only things that are free while they are empty. [The guide](docs/guide.md) walks through finding the mistakes, fixing them and deleting the lab.

## How it works

```mermaid
flowchart LR
    A[azure.py<br>reads the account] --> B[checks.py<br>28 small functions]
    P[prices.py<br>public price list] --> B
    B --> C[report.py<br>one HTML file]
    D[demo.py<br>made-up account] -.-> B
```

The checks get plain data and never talk to Azure, so all of them are tested without an account:

    python3 -m unittest discover -s tests -t .

## What it can't tell you

It reads settings, one at a time. If a firewall lets everyone in, it says so, even when a second firewall behind it would still stop them. It does not look inside machines, files or code, and it does not know every Azure service. The floor plan marks anything it has no check for. A clean report means that these 28 checks found nothing, not that an account is safe. For real companies, Microsoft Defender for Cloud goes much further.

# Guide: run it, understand it, explain it

## 1. A real before and after, for free

Do this in [Azure Cloud Shell](https://shell.azure.com) (Bash), from the folder of this repository.

**Build the lab.** It makes a storage account anyone can read, and a firewall that lets the internet in. The storage is empty and there is no machine behind the firewall, so nobody can do harm.

    export ARM_SUBSCRIPTION_ID=$(az account show --query id --output tsv)
    cd lab
    terraform init
    terraform apply
    cd ..

**Look at the damage.** The report turns red, with three open doors in the room `safety-lab`.

    python3 check.py
    download reports/report.html

**Fix it** with the commands from the report. Then check again. The doors are shut, and the report lists what you fixed.

**Tidy up.** This deletes the lab and nothing else.

    cd lab
    terraform destroy

### What it costs

By default nothing: empty storage, virtual networks and firewalls have no fixed price.

`terraform apply -var paid=true` also adds an unused public address and an unused disk, so the money checks have something to find. Those two cost about €3.70 a month together, or half a cent an hour, and **that comes out of your Azure credit** until you destroy the lab.

## 2. How the code fits together

| File | Its job | The idea to remember |
| --- | --- | --- |
| `check.py` | Starts everything, remembers the last result | Reads, checks, then writes the report |
| `checker/azure.py` | Asks Azure for lists of resources | Read-only, and the sign-in goes to one address |
| `checker/checks.py` | The 28 checks | Each is a small function: account in, problems out |
| `checker/prices.py` | Looks up public prices | Shows no price rather than a wrong one |
| `checker/report.py` | Builds the page | Everything from Azure is escaped, because names can contain code |
| `checker/demo.py` | The made-up account | Same shape as Azure's answers, so tests use the real code |

Read one check first, for example `storage-http` in `checks.py`. All the others work the same way.

**Make it yours.** Add a check. Good first ones: a storage account without soft delete, or a web app that still accepts old TLS. Write the function, add a mistake to `demo.py`, and add a test. Being able to say "I added this one myself, and here is how" is worth more in an interview than the whole rest.

## 3. Questions you may get in an interview

**What does it do, in one sentence?** It reads an Azure account, finds risky settings and things you pay for but don't use, and tells you how to fix each one.

**How do you know that it can't break anything?** It only sends `GET` requests, which read. A test fails if someone adds another kind. In a company I would also run it with the Reader role, so Azure itself would refuse a change.

**How does it sign in?** It borrows a short-lived token from the Azure command line tool. No password or key is stored.

**What is a network security group?** A firewall for a network or a machine. Its rules have a priority, and the first rule that fits decides. So my check can't just look for "SSH is allowed": a rule above it may already block it.

**What was a tricky part?** Two things. First, "couldn't check" must never look like "fine". If Azure refuses a list, every check that needs it says so. Second, Azure does not offer cost data to programs for student accounts, so I use the public price list and match each resource to its price.

**Why is a stopped virtual machine still charged?** Shutting it down from the inside leaves the hardware reserved. Only "deallocated" releases it.

**What is wrong with "Allow Azure services" on a database?** It lets in every computer on Azure, including other customers' computers.

**Why not use Microsoft Defender for Cloud?** A company should. I built this to understand what such tools look at, and it adds wasted money and explanations for beginners.

**Where can it be wrong?** It judges each firewall on its own. A port can be open in one and closed in the next, so a stranger might still not get in. I report it anyway, because one change to the other firewall would expose it.

**Why doesn't it read the settings of App Service websites?** Azure only gives those out through a `POST` request, because they can hold passwords. I kept the promise that the tool sends `GET` requests only.

**What would you add next?** Looking at all firewalls on a path together, a weekly run that sends a message when a new problem appears, and more services. The checks are separate from the rest, so adding one touches one file.

**Did you use AI?** Say yes, and be ready to explain the code. Many companies now ask, and knowing why each part is there is what counts.

## 4. If something goes wrong

| Message | What to do |
| --- | --- |
| "Azure did not accept the sign-in" | Type `az login`, then try again |
| "Your account is not allowed to read this" | Ask an owner of the subscription for the Reader role |
| `RequestDisallowedByAzure` in the lab | Your subscription doesn't allow that region. Try `terraform apply -var location=westeurope` or another one |
| No prices in the report | Microsoft's price list didn't answer. The rest of the report is still right |

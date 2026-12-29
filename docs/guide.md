# Guide: run it and understand it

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

**Make it yours.** Add a check. Good first ones: a storage account without soft delete, or a web app that still accepts old TLS. Write the function, add a mistake to `demo.py`, and add a test.

## 3. If something goes wrong

| Message | What to do |
| --- | --- |
| "Azure did not accept the sign-in" | Type `az login`, then try again |
| "Your account is not allowed to read this" | Ask an owner of the subscription for the Reader role |
| `RequestDisallowedByAzure` in the lab | Your subscription doesn't allow that region. Try `terraform apply -var location=westeurope` or another one |
| No prices in the report | Microsoft's price list didn't answer. The rest of the report is still right |

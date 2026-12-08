# HPC quick guide

This guide is a general starting point. Your administrator's current documentation takes
precedence for hostnames, partitions, resource limits, storage policies, and support contacts.

## Connect and transfer files

Use the login host and account name supplied by your administrator. Change the temporary password
at first login, and keep credentials private.

```bash
ssh yourusername@<login-host>
scp data.csv yourusername@<login-host>:~/project/
rsync -avP mydata/ yourusername@<login-host>:~/project
```

Use the login node for editing, file transfers, and brief checks. Submit long-running or resource
intensive work through the scheduler.

## Storage

Use your home directory for code and results that need to persist. Use scratch storage for
temporary job data only, and copy important results back before jobs finish. Check your cluster's
quota and cleanup policy with its administrator.

## Submit work with Slurm

Check available partitions and GPU types with `sinfo` and `sinfo -o "%P %G %c %m"`. Select a
partition and resource request supported by your account.

```bash
srun --partition=<partition> --cpus-per-task=4 --mem=16G --time=01:00:00 --pty bash
```

For batch jobs, create an output directory before calling `sbatch`:

```bash
mkdir -p logs
sbatch job.sh
```

Use `squeue -u "$USER"` to check queued jobs, `sacct -j <job-id>` for completed jobs, and
`scancel <job-id>` to cancel a job. Request only the CPU, memory, GPU and time you need. Large or
long jobs can affect shared capacity and may require extra approval.

## Software and support

Use the modules provided by your cluster when possible. Do not use `sudo` or alter shared software.
For account, quota, or scheduler questions, follow your administrator's support process.

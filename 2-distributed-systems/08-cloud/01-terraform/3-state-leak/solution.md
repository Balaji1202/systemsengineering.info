In plain text:

- `terraform.tfstate`, in the `random_password` resource's `result` attribute;
- the same file, in the database resource's `password` attribute;
- every copy of that file: the teammate's commit, so the **git history of every clone**, forever, even if the file is deleted later; plus `terraform.tfstate.backup`;
- `terraform output -json` prints it, since `sensitive` only hides values from the normal terminal output.

The `sensitive` flag protected none of these.

A better design: let the database service generate and own the password. On AWS, `manage_master_user_password = true` on `aws_db_instance` makes RDS create the master password, store it in Secrets Manager and rotate it; the application reads it from there at startup with its own permissions ([Secrets management](info:secrets-management)). Terraform only knows the secret's identifier. Independently of that: state goes into an encrypted, access-controlled remote backend, `*.tfstate*` goes into `.gitignore`, and the already committed password must be **rotated**, because removing it from git doesn't remove it from history.

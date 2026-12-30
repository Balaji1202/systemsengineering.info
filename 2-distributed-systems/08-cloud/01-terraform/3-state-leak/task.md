importance: 4

---

# Where does the password go?

A configuration creates a database password with the `random_password` resource, passes it to `aws_db_instance` as `password`, and marks an output containing it `sensitive = true`. The state is stored in a local `terraform.tfstate` that a teammate commits "so everyone has it".

List every place the password now exists in plain text, and propose a design where Terraform never handles it.

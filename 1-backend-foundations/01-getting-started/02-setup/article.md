# Setup

A backend needs more than a compiler: it needs the services your code talks to, running on your own machine, where you can break them on purpose. Part 1 needs Java 25, Docker, a PostgreSQL 18 server, a Redis 8 server, the command-line clients for both, and a folder for your work. You set them up once, here; later articles assume they're running. At the end, a small Java program checks the whole setup.

If you followed [java.info](https://balaji1202.github.io/java.info/), you already have most of this.

## Java 25

Check your version:

```bash
java -version
```

```
openjdk version "25.0.5.1" 2026-11-17 LTS
OpenJDK Runtime Environment Temurin-25.0.5.1+2 (build 25.0.5.1+2-LTS)
OpenJDK 64-Bit Server VM Temurin-25.0.5.1+2 (build 25.0.5.1+2-LTS, mixed mode, sharing)
```

Any build of 25 or later works. If you don't have it, follow [Installing the JDK](https://balaji1202.github.io/java.info/install-jdk.html).

Most examples are single files that you run directly, without compiling first or creating a project:

```bash
java Preflight.java
```

## Docker

PostgreSQL, Redis, and later Kafka and a PostgreSQL image with the pgvector extension (for [search](info:vector-indexes)) run as Docker containers, so you don't install any of them on your machine. Any Docker-compatible runtime works: Docker Desktop, Docker Engine on Linux, OrbStack, Colima, or Podman with its Docker compatibility. Check that the daemon is running:

```bash
docker version --format '{{.Server.Version}}'
```

It prints a version number. If it says it can't connect to the Docker daemon, start Docker Desktop (or your runtime) and try again. If containers are new to you, read [Docker](https://balaji1202.github.io/java.info/docker.html) first. You'll see how containers work underneath in [Namespaces](info:namespaces) and [cgroups](info:cgroups).

## A working folder

Make a folder for everything you'll write in this tutorial:

```bash
mkdir -p ~/systems-lab
cd ~/systems-lab
git init
```

Keeping it in git means you can see what you changed and go back when an experiment breaks something.

The database needs a password. It's only for your local server, but treat it like a real one anyway: keep it out of code and out of git. Create a file named `.env` in the folder:

```bash
PGPASSWORD=pick-a-local-password
```

and a `.gitignore` that excludes it:

```
.env
```

Load it into your shell whenever you open a new terminal:

```bash
set -a; source .env; set +a
```

`set -a` exports every variable the file defines, so programs you start from this shell, including Java programs and `psql`, can read `PGPASSWORD`.

## Start PostgreSQL

```bash
docker run -d --name se-postgres \
  -e POSTGRES_PASSWORD="$PGPASSWORD" \
  -p 127.0.0.1:5432:5432 \
  -v se-pgdata:/var/lib/postgresql \
  postgres:18
```

Line by line:

- `-d --name se-postgres` runs the container in the background under a name you can refer to later.
- `-e POSTGRES_PASSWORD=...` sets the password of the `postgres` superuser, taken from your environment.
- `-p 127.0.0.1:5432:5432` makes the server reachable at `localhost:5432` from your machine only, not from other machines on your network.
- `-v se-pgdata:/var/lib/postgresql` stores the data in a Docker **volume** named `se-pgdata`. The data then survives when the container is removed and recreated.
- `postgres:18` is the image: PostgreSQL major version 18, with the latest minor release.

```warn header="The password is set only once"
`POSTGRES_PASSWORD` is used only when the container starts with an **empty** volume and creates a new database cluster. If you later recreate the container with a different password but the same volume, the old password still applies and connections fail with `password authentication failed for user "postgres"`. Either use the old password, or delete the volume (`docker volume rm se-pgdata`, which deletes all the data) and start again.
```

```warn header="Older guides use a different volume path"
Images for PostgreSQL 17 and earlier keep their data in `/var/lib/postgresql/data`, and many guides still mount that path. The PostgreSQL 18 image keeps it in a version-specific folder under `/var/lib/postgresql`, so mount `/var/lib/postgresql` as shown above.
```

### Pin your versions

`postgres:18` moves to each new minor release (18.7, 18.8, and so on) when you pull. Minor releases contain only bug and security fixes, so that's usually what you want. For a setup that must be exactly reproducible, pin the full version, such as `postgres:18.7`. Never use `postgres:latest` in anything you want to keep working: one day it becomes version 19 and your data folder no longer matches.

## psql

**psql** is PostgreSQL's command-line client. The image includes it, so you can run it inside the container without installing anything:

```bash
docker exec -it se-postgres psql -U postgres
```

```
psql (18.7 (Debian 18.7-1.pgdg13+5))
Type "help" for help.

postgres=#
```

`docker exec -it` runs a command inside a running container with an interactive terminal. Inside the container, connections from the same machine don't need a password.

Try a query (end each statement with a semicolon):

```sql
SELECT version();
```

```
                                                         version
--------------------------------------------------------------------------------------------------------------------------
 PostgreSQL 18.7 (Debian 18.7-1.pgdg13+5) on aarch64-unknown-linux-gnu, compiled by gcc (Debian 14.2.0-19) 14.2.0, 64-bit
(1 row)
```

Now create the database the [SQL chapter](info:select-basics) uses:

```sql
CREATE DATABASE shop;
```

```
CREATE DATABASE
```

A few psql commands are worth knowing from the start. They begin with a backslash and don't need a semicolon:

| Command | What it does |
|---|---|
| `\l` | List databases. |
| `\c shop` | Connect to the `shop` database. |
| `\dt` | List tables in the current database. |
| `\d orders` | Describe a table: columns, types, keys, and indexes. |
| `\x` | Toggle expanded output, one column per line (good for wide rows). |
| `\timing` | Toggle printing how long each statement took. |
| `\?` | List all commands. |
| `\q` | Quit. |

To open psql directly in a database, add `-d`:

```bash
docker exec -it se-postgres psql -U postgres -d shop
```

```smart header="Installing psql on your machine"
You can also install the client locally, which is handy for running SQL files from your folder: `brew install libpq` on macOS (then add its `bin` folder to your `PATH`, as Homebrew explains), or `sudo apt install postgresql-client` on Debian and Ubuntu. Connect with `psql -h localhost -U postgres -d shop`. A local psql reads `PGPASSWORD` from the environment, so it won't ask for the password. Either way works for this tutorial: every command is shown with `docker exec`.
```

## Start Redis

Redis is an in-memory data store you'll use for caching, rate limiting, and queues from [Redis](info:redis) on. Start it the same way:

```bash
docker run -d --name se-redis \
  -p 127.0.0.1:6379:6379 \
  redis:8
```

Without a volume, Redis data disappears when the container is removed. That's fine for now: everything we store in Redis can be rebuilt. [Redis](info:redis) covers persistence.

```warn header="Keep Redis on localhost"
A Redis server started like this has no password. Publishing it as `-p 6379:6379` would expose it to every machine on your network. Binding to `127.0.0.1` keeps it private to your machine. Unprotected Redis servers on the internet are found and abused within minutes.
```

**redis-cli** is Redis's command-line client, and it's also in the image:

```bash
docker exec -it se-redis redis-cli
```

```
127.0.0.1:6379> PING
PONG
127.0.0.1:6379> SET greeting "hello from redis"
OK
127.0.0.1:6379> GET greeting
"hello from redis"
127.0.0.1:6379> exit
```

## Stopping and starting

The containers keep running in the background until you stop them or restart your machine:

```bash
docker ps                                # what's running
docker stop se-postgres se-redis        # stop both
docker start se-postgres se-redis       # start them again, with the same settings and data
```

To start completely fresh, remove the containers and the volume, then run the `docker run` commands again:

```bash
docker rm -f se-postgres se-redis
docker volume rm se-pgdata              # deletes all PostgreSQL data
```

## Smoke test

Let's check the whole setup from Java. Create `Preflight.java` in your folder:

```java
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.Socket;
import java.nio.charset.StandardCharsets;

public class Preflight {

    public static void main(String[] args) throws Exception {
        System.out.println("Java " + Runtime.version());

        // PostgreSQL: can we open a TCP connection to its port?
        try (Socket socket = new Socket("localhost", 5432)) {
            System.out.println("PostgreSQL port 5432: open");
        }

        // Redis: send a PING command and read the reply.
        try (Socket socket = new Socket("localhost", 6379)) {
            OutputStream out = socket.getOutputStream();
            out.write("PING\r\n".getBytes(StandardCharsets.UTF_8));
            out.flush();
            var in = new BufferedReader(
                    new InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8));
            System.out.println("Redis replied: " + in.readLine());
        }
    }
}
```

Run it:

```bash
java Preflight.java
```

```
Java 25.0.5.1+2-LTS
PostgreSQL port 5432: open
Redis replied: +PONG
```

Look at what the Redis part does. There's no Redis library: the program opens a TCP connection, writes the six bytes `PING\r\n`, and reads a line back. `+PONG` is Redis's reply in its own wire format, where `+` marks a simple string. Every database, cache, and broker in this tutorial is like this underneath: a server process listening on a port, speaking a protocol over TCP. Client libraries are convenient wrappers around those bytes. You'll write a TCP server yourself in [A TCP server and HTTP parser](info:tcp-server-http-parser).

If one of the services isn't running, you get `java.net.ConnectException: Connection refused` for that port.

## When it doesn't work

| What you see | Likely cause | Fix |
|---|---|---|
| `Cannot connect to the Docker daemon` | Docker isn't running. | Start Docker Desktop or your runtime. |
| `Bind for 127.0.0.1:5432 failed: port is already allocated` | Another PostgreSQL (or another container) is using the port. | Stop it, or publish a different port, such as `-p 127.0.0.1:55432:5432`, and use that port instead: in `Preflight`, and later in the `DB_URL` variable the Java examples read. |
| `Conflict. The container name "/se-postgres" is already in use` | The container exists from an earlier run. | `docker start se-postgres`, or `docker rm -f se-postgres` and run again. |
| `password authentication failed for user "postgres"` | The volume was created with a different password. | See the warning about the password above. |
| `Connection refused` in `Preflight` | The container isn't running or the port differs. | `docker ps`, then `docker start ...` or fix the port. |
| `PGPASSWORD` is empty in a new terminal | `.env` isn't loaded. | `set -a; source .env; set +a` |

## Summary

- You need Java 25 or later and a Docker-compatible runtime.
- PostgreSQL 18 runs as `se-postgres` on `localhost:5432`, with its data in the `se-pgdata` volume and the password from `PGPASSWORD`. Mount `/var/lib/postgresql` for version 18.
- Redis 8 runs as `se-redis` on `localhost:6379`, bound to `127.0.0.1` because it has no password.
- Use `docker exec -it se-postgres psql -U postgres -d shop` and `docker exec -it se-redis redis-cli` to talk to them.
- Pin image versions (`postgres:18`, `redis:8`, or exact minor versions), and keep passwords in `.env`, out of code and git.

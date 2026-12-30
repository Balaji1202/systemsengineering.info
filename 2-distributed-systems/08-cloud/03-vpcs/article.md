# Cloud networks: VPCs, subnets and security groups

The scheduler's database should accept connections from the API servers and the workers, and from nothing else. Cloud networking is the set of rules that makes that true: **which machines can reach which, on which ports, from where.**

Getting them right is one of the cheapest and most effective security controls there is. A database with no route from the internet can't be attacked from the internet, however weak its password. This article designs the network for [the scheduler](info:capstone-rfc) on AWS and writes it in [Terraform](info:terraform). As in the rest of this chapter, the configuration wasn't applied to a real account; the address arithmetic was run.

## The building blocks

- **VPC** (virtual private cloud): your own private network inside the cloud, with an address range you choose, written as a **CIDR block** such as `10.20.0.0/16`.
- **Subnet**: a slice of the VPC's addresses, in one **availability zone** (one data center, or a group of them, with independent power and networking).
- **Route table**: for each destination, where traffic goes next. Each subnet uses one.
- **Internet gateway**: connects the VPC to the internet, both ways.
- A subnet is **public** if its route table sends internet traffic (`0.0.0.0/0`) to the internet gateway. It's **private** if it doesn't.
- **NAT gateway**: lets machines in private subnets open **outbound** connections to the internet (to call a third-party API, say) without being reachable **inbound**. It's the same trick your home router plays.
- **Security group**: a firewall attached to each network interface, listing what's allowed in and out. It's **stateful**: if a connection is allowed in, its replies are allowed out automatically.
- **Network ACL**: an optional, stateless filter per subnet; a coarse second layer most designs leave at its default.
- **VPC endpoints**: private paths from the VPC to cloud services such as S3, without going through the internet or a NAT gateway.

## CIDR in practice

`10.20.0.0/16` means "the first 16 bits are fixed". The other 16 bits are free, which gives 2¹⁶ = 65,536 addresses. Each extra bit of prefix halves the block: a `/20` has 4,096 addresses, a `/24` has 256.

The arithmetic is simple enough to write yourself. `Cidr.java` represents an IPv4 address as a 32-bit number, so a block is a range of numbers:

```java
// A CIDR block: a network address and a prefix length, e.g. 10.20.0.0/16.
record Cidr(int address, int prefix) {

    static Cidr parse(String s) {
        String[] parts = s.split("/");
        int address = 0;
        for (String octet : parts[0].split("\\.")) {
            address = (address << 8) | Integer.parseInt(octet);
        }
        return new Cidr(address, Integer.parseInt(parts[1]));
    }

    long size() {
        return 1L << (32 - prefix);
    }

    long first() {
        return Integer.toUnsignedLong(address);
    }

    long last() {
        return first() + size() - 1;
    }

    boolean overlaps(Cidr other) {
        return first() <= other.last() && other.first() <= last();
    }

    // Split into consecutive blocks with a longer prefix: a /16 into sixteen /20s.
    java.util.List<Cidr> split(int newPrefix) {
        var result = new java.util.ArrayList<Cidr>();
        long step = 1L << (32 - newPrefix);
        for (long a = first(); a <= last(); a += step) {
            result.add(new Cidr((int) a, newPrefix));
        }
        return result;
    }

    static String ip(long a) {
        return (a >> 24 & 255) + "." + (a >> 16 & 255) + "." + (a >> 8 & 255) + "." + (a & 255);
    }

    @Override
    public String toString() {
        return ip(first()) + "/" + prefix;
    }

    public static void main(String[] args) {
        var vpc = parse("10.20.0.0/16");
        System.out.println(vpc + " has " + vpc.size() + " addresses");
        for (var subnet : vpc.split(20).subList(0, 4)) {
            System.out.printf("%-15s %5d addresses, %5d usable on AWS  (%s - %s)%n",
                    subnet, subnet.size(), subnet.size() - 5, ip(subnet.first()), ip(subnet.last()));
        }
        System.out.println("overlaps 10.20.8.0/22? " + vpc.overlaps(parse("10.20.8.0/22")));
        System.out.println("overlaps 10.21.0.0/16? " + vpc.overlaps(parse("10.21.0.0/16")));
    }
}
```

`java Cidr.java` prints:

```
10.20.0.0/16 has 65536 addresses
10.20.0.0/20     4096 addresses,  4091 usable on AWS  (10.20.0.0 - 10.20.15.255)
10.20.16.0/20    4096 addresses,  4091 usable on AWS  (10.20.16.0 - 10.20.31.255)
10.20.32.0/20    4096 addresses,  4091 usable on AWS  (10.20.32.0 - 10.20.47.255)
10.20.48.0/20    4096 addresses,  4091 usable on AWS  (10.20.48.0 - 10.20.63.255)
overlaps 10.20.8.0/22? true
overlaps 10.21.0.0/16? false
```

AWS reserves 5 addresses in every subnet (the network address, the router, DNS, one for future use, and the broadcast address), hence 4,091.

Why care about the arithmetic?

- **Ranges must not overlap if networks will ever be connected**: two VPCs peered together, a VPN to the office, a partner's network. Overlapping ranges can't be routed, and fixing it later means renumbering a live network. Plan the address space for the whole company early, and keep a record of who uses what.
- **Subnets that are too small** are a surprisingly common production problem. In Kubernetes on AWS, for example, every Pod usually gets its own VPC address, so a cluster can use up a `/24` quickly.

## The layered design

The standard shape has three tiers of subnets, each repeated in at least two availability zones:

![A VPC with public, app and data subnets in two zones](vpcs-layers.svg)

- **Public subnets** hold only what must be reachable from the internet: the load balancer, and the NAT gateway.
- **App subnets** (private) hold the API and the workers. They can reach out through the NAT gateway, but nothing can reach in except through the load balancer.
- **Data subnets** (private) hold Postgres and other stateful services. They have **no route to the internet at all**, in either direction.

Two zones, because a zone can fail as a unit. With the API in both zones and a Postgres standby in the second one ([Replication](info:replication)), losing a zone costs capacity, not the service.

## Security groups: who may talk to whom

Write rules as relationships between groups, not as lists of IP addresses:

| Security group | Allowed in | Allowed out |
|---|---|---|
| `lb` | 443 from anywhere | 8080 to `app` |
| `app` | 8080 from `lb` only | 5432 to `db`; 443 to the internet (through NAT) |
| `db` | 5432 from `app` only | nothing |

The database accepts connections only from the application, and the application only from the load balancer. A rule that references a group follows the instances as they scale, move and change addresses, and it states the intent ("the app tier may reach the database") directly. A `0.0.0.0/0` anywhere other than the load balancer's inbound rule deserves a hard look.

Outbound rules matter as much as inbound. If a worker is compromised, its outbound rules decide where it can send your data. "443 to anywhere" is a common compromise; [Egress control](info:egress-control) narrows it further.

## The network in Terraform

The VPC and its subnets. `cidrsubnet(range, 4, n)` adds 4 bits to the prefix (a `/16` becomes a `/20`) and picks block number `n`, the same split our Java program did:

```hcl
data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  zones = slice(data.aws_availability_zones.available.names, 0, 2)
}

resource "aws_vpc" "main" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "scheduler-${var.env}" }
}

resource "aws_subnet" "public" {
  count             = 2
  vpc_id            = aws_vpc.main.id
  availability_zone = local.zones[count.index]
  cidr_block        = cidrsubnet(aws_vpc.main.cidr_block, 4, count.index) # 10.20.0.0/20, 10.20.16.0/20
}

resource "aws_subnet" "app" {
  count             = 2
  vpc_id            = aws_vpc.main.id
  availability_zone = local.zones[count.index]
  cidr_block        = cidrsubnet(aws_vpc.main.cidr_block, 4, count.index + 2) # 10.20.32.0/20, 10.20.48.0/20
}

resource "aws_subnet" "data" {
  count             = 2
  vpc_id            = aws_vpc.main.id
  availability_zone = local.zones[count.index]
  cidr_block        = cidrsubnet(aws_vpc.main.cidr_block, 4, count.index + 4) # 10.20.64.0/20, 10.20.80.0/20
}
```

`count = 2` creates two of each, addressed as `aws_subnet.app[0]` and `aws_subnet.app[1]`. The `data` source reads the region's zones instead of hard-coding their names.

Routing makes the tiers what they are:

```hcl
resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
}

resource "aws_route_table_association" "public" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_eip" "nat" {
  domain = "vpc"
}

resource "aws_nat_gateway" "main" {
  allocation_id = aws_eip.nat.id
  subnet_id     = aws_subnet.public[0].id
}

resource "aws_route_table" "app" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block     = "0.0.0.0/0"
    nat_gateway_id = aws_nat_gateway.main.id
  }
}

resource "aws_route_table_association" "app" {
  count          = 2
  subnet_id      = aws_subnet.app[count.index].id
  route_table_id = aws_route_table.app.id
}
```

The data subnets get no association, so they use the VPC's main route table, which only knows the VPC's own range. No internet gateway, no NAT: no way out, no way in.

```smart header="One NAT gateway or two"
This design has a single NAT gateway, in zone a. If that zone fails, the app subnets in zone b lose their outbound internet access too. A NAT gateway per zone fixes that, at roughly twice the NAT cost. It's a typical trade-off between money and availability; [Managed services and cost](info:managed-services-cost) is about making it on purpose.
```

The security groups. Rules are separate resources, which keeps each one readable and reviewable on its own:

```hcl
resource "aws_security_group" "lb" {
  name   = "scheduler-lb-${var.env}"
  vpc_id = aws_vpc.main.id
}

resource "aws_security_group" "app" {
  name   = "scheduler-app-${var.env}"
  vpc_id = aws_vpc.main.id
}

resource "aws_security_group" "db" {
  name   = "scheduler-db-${var.env}"
  vpc_id = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "lb_https" {
  security_group_id = aws_security_group.lb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "lb_to_app" {
  security_group_id            = aws_security_group.lb.id
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
}

resource "aws_vpc_security_group_ingress_rule" "app_from_lb" {
  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.lb.id
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
}

resource "aws_vpc_security_group_egress_rule" "app_to_db" {
  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.db.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_vpc_security_group_egress_rule" "app_https_out" {
  security_group_id = aws_security_group.app.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_ingress_rule" "db_from_app" {
  security_group_id            = aws_security_group.db.id
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}
```

```warn header="The console's default allows all outbound traffic"
A security group created in the AWS console comes with one rule: all outbound traffic allowed. Terraform's `aws_security_group` removes that default rule, so a group with no egress rules can send nothing at all. That's what we want, but it surprises people moving from the console to code: "the app can't reach the database" usually means a missing *egress* rule.
```

## Reaching what you shouldn't expose

- **No public IPs** on application servers or databases.
- **Admin access** goes through a managed session service (such as AWS Systems Manager Session Manager) or an identity-aware proxy, never SSH open to the world.
- **Service to service:** private DNS names, and mutual TLS where identity matters ([mTLS](info:mtls)).
- **Cloud services** such as S3 and the secrets service: through VPC endpoints, which keep traffic off the internet and out of NAT gateway charges.
- **Public endpoints** sit behind a CDN or web application firewall, and the origin accepts traffic only from it, so attackers can't go around it.

## Traffic costs money

Cloud networks have a price list. Traffic within one zone is usually free; traffic **between zones** and **out to the internet** is billed per gigabyte, and NAT gateways charge for every gigabyte they process. A chatty design that spreads two tightly coupled services across zones, or sends all its S3 traffic through a NAT gateway, can produce a surprising bill. Keep chatty components close, use VPC endpoints for cloud services, and cache at the edge. [The next article](info:managed-services-cost) puts numbers on this.

## Other clouds

| AWS | Google Cloud | Azure |
|---|---|---|
| VPC (one region) | VPC network (global; subnets are regional) | Virtual network (VNet) |
| Subnet (one zone) | Subnet (one region, all its zones) | Subnet |
| Security group | Firewall rules, targeted by network tags or service accounts | Network security group (NSG) |
| Internet gateway | A default internet route, created with the network | No separate resource: public IPs and public load balancers |
| NAT gateway | Cloud NAT | NAT Gateway |
| VPC endpoint | Private Google Access, Private Service Connect | Private endpoint, service endpoint |

The design is the same everywhere: public entry points only where needed, private tiers behind them, rules that say who may talk to whom, and at least two zones.

## Summary

- A VPC is your private network; subnets slice it per zone; route tables make a subnet public (route to an internet gateway) or private.
- Plan CIDR ranges early: they must not overlap with networks you'll ever connect, and they must leave room to grow.
- Layer the network: public (load balancer, NAT), app (private, outbound through NAT), data (no internet route at all), in at least two zones.
- Security groups are stateful firewalls; write rules between groups, and treat outbound rules as seriously as inbound ones.
- Cross-zone traffic, internet egress and NAT processing are billed: network design is also cost design.

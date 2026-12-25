import livehub

PROJECT = {"title": "Bridge", "brief": "Make something small together."}


class ProjectThatStartsAtOnce(livehub.LiveHub):
    def test_a_project_picked_up_before_it_is_counted_is_answered(self):
        cookie = self.join("Hosts")
        add_project = self.store.add_project

        def add_and_pick_up(*project):
            pid = add_project(*project)
            self.store.start_next_project()
            return pid
        self.store.add_project = add_and_pick_up
        status, answer, _ = self.request("POST", "/api/projects", PROJECT, cookie)
        self.assertEqual((status, answer["ahead"]), (200, 0))
        self.assertEqual(self.store.project(answer["id"])["status"], "active")

    def test_projects_that_wait_are_counted(self):
        cookie = self.join("Hosts")
        ahead = [self.request("POST", "/api/projects", PROJECT, cookie)[1]["ahead"] for _ in range(3)]
        self.assertEqual(ahead, [0, 1, 2])

    def test_a_first_project_that_arrives_while_the_queue_is_read_does_not_stop_it(self):
        self.join("Hosts")
        store, read = self.store, self.store.host_ids

        def someone_adds_a_project():
            store.add_project("Bridge", "Make something small together.", "Newcomer", 0, 0, 99)
            return read()
        store.host_ids = someone_adds_a_project
        self.assertEqual(len(store.queued_projects()), 1)
